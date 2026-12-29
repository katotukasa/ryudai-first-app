class Tap extends AudioWorkletProcessor {
  process([input]) {
    if (input[0]) {
      const out = new Float32Array(input[0].length);
      for (const ch of input) for (let i = 0; i < out.length; i++) out[i] += ch[i] / input.length;
      this.port.postMessage(out, [out.buffer]);
    }
    return true;
  }
}
registerProcessor("tap", Tap);
