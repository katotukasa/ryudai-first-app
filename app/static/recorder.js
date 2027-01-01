// 録音とファイルの読み込み。どちらも採点に使う 22.05kHz モノラル WAV にそろえる。
const RATE = 22050;
export const MAX_SECONDS = 15 * 60;

export async function toWav(samples, rate) {
  const ctx = new OfflineAudioContext(1, Math.max(1, Math.round((samples.length / rate) * RATE)), RATE);
  const buf = ctx.createBuffer(1, samples.length, rate);
  buf.copyToChannel(samples, 0);
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.connect(ctx.destination);
  src.start();
  const x = (await ctx.startRendering()).getChannelData(0);
  const out = new DataView(new ArrayBuffer(44 + x.length * 2));
  const text = (o, t) => [...t].forEach((c, i) => out.setUint8(o + i, c.charCodeAt(0)));
  text(0, "RIFF"); out.setUint32(4, 36 + x.length * 2, true); text(8, "WAVEfmt ");
  out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, 1, true);
  out.setUint32(24, RATE, true); out.setUint32(28, RATE * 2, true); out.setUint16(32, 2, true); out.setUint16(34, 16, true);
  text(36, "data"); out.setUint32(40, x.length * 2, true);
  for (let i = 0; i < x.length; i++) out.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x[i])) * 32767, true);
  return new Blob([out], { type: "audio/wav" });
}

export async function fileToWav(file) {
  const ctx = new AudioContext();
  try {
    const buf = await ctx.decodeAudioData(await file.arrayBuffer());
    if (buf.duration > MAX_SECONDS) throw new Error("録音は 15 分以内のファイルを選んでください。");
    const mix = new Float32Array(buf.length);
    for (let c = 0; c < buf.numberOfChannels; c++) {
      const d = buf.getChannelData(c);
      for (let i = 0; i < mix.length; i++) mix[i] += d[i] / buf.numberOfChannels;
    }
    return { wav: await toWav(mix, buf.sampleRate), seconds: buf.duration };
  } catch (e) {
    if (e instanceof DOMException) throw new Error("この音声ファイルは開けません。mp3・m4a・wav などを選んでください。");
    throw e;
  } finally { ctx.close(); }
}

// onsound には、届いた音をそのまま渡す
export async function record(onlevel, onsound) {
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode)
    throw new Error("この接続では録音できません。https で開くか、下から録音ファイルを選んでください。");
  let stream;
  try {
    // 会話向けの補正はピアノの音を削るので、すべて切る
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  } catch (e) {
    throw new Error(e.name === "NotFoundError" ? "マイクが見つかりません。" : "マイクを使えません。ブラウザの設定でマイクを許可してください。");
  }
  const ctx = new AudioContext(), chunks = [];
  let n = 0, lock;
  const close = () => { stream.getTracks().forEach((t) => t.stop()); lock?.release().catch(() => {}); if (ctx.state !== "closed") ctx.close(); };
  try {
    await ctx.audioWorklet.addModule("worklet.js");
    await ctx.resume();
    const tap = new AudioWorkletNode(ctx, "tap", { numberOfOutputs: 0 });
    tap.port.onmessage = ({ data }) => {
      if (n / ctx.sampleRate >= MAX_SECONDS) return;
      chunks.push(data);
      n += data.length;
      let peak = 0;
      for (const v of data) peak = Math.max(peak, Math.abs(v));
      onlevel(peak, n / ctx.sampleRate);
      onsound?.(data, ctx.sampleRate);
    };
    ctx.createMediaStreamSource(stream).connect(tap);
  } catch (e) { close(); throw e; }
  navigator.wakeLock?.request("screen").then((l) => (lock = l)).catch(() => {});
  return {
    cancel: close,
    async stop() {
      const rate = ctx.sampleRate;
      close();
      const all = new Float32Array(n);
      let o = 0;
      for (const c of chunks) { all.set(c, o); o += c.length; }
      return { wav: await toWav(all, rate), seconds: n / rate };
    },
  };
}
