// 画面の動きを止めないよう、聞き取りは別の所で動かす
import { Follower } from "./follower.js";
let f = null;
onmessage = ({ data }) => {
  if (data.events) f = new Follower(data.rate, data.events, data.way);
  else if (f) { const r = f.push(data); if (r) postMessage(r); }
};
