/* For test_friend_page.py, before any script of the page: it keeps the checksums that the engine
   tells, and makes the way to the other browser as long as over the internet. */
window.sums = new Map(); window.refused = []; window.asked = [];
addEventListener("securitypolicyviolation", event =>
  refused.push(event.violatedDirective + " " + event.blockedURI));
{
  const Real = Worker;
  window.Worker = class extends Real {
    constructor(...all) {
      super(...all);
      window.newest = this;
      this.addEventListener("message", ({data}) => {
        if (data?.type === "sum") sums.set(`${data.turn} ${data.frame}`, data.sum);
      });
    }
  };
  const Peer = RTCPeerConnection;
  window.RTCPeerConnection = class extends Peer {
    constructor(how) { super(how); asked.push(how.iceServers.length); }
  };
  /* The way to the other browser takes as long as over the internet. */
  const {send} = RTCDataChannel.prototype;
  const queue = [];
  let last = 0;
  RTCDataChannel.prototype.send = function (data) {
    const go = () => this.readyState === "open" && send.call(this, data);
    const wait = 30 + 25 * Math.random();
    if (this.label === "quick") return void (Math.random() > 0.03 && setTimeout(go, wait));
    if (document.visibilityState === "hidden") return go();
    queue.push(go);
    last = Math.max(last, performance.now() + wait);
    setTimeout(() => queue.shift()(), last - performance.now());
  };
}
