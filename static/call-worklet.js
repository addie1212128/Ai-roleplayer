// LANTERN voice calls: hands the microphone's samples to the page in ~20 ms blocks.
// Runs on the audio thread (AudioWorklet); the page finds where speech starts and
// ends and builds the clip that is transcribed. Nothing here is recorded or kept.
class LanternMicTap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size = 1024;                         // ~21 ms at 48 kHz
    this.buf = new Float32Array(this.size);
    this.n = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      for (let i = 0; i < ch.length; i++) {
        this.buf[this.n++] = ch[i];
        if (this.n === this.size) {
          this.port.postMessage(this.buf, [this.buf.buffer]);
          this.buf = new Float32Array(this.size);
          this.n = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("lantern-mic-tap", LanternMicTap);
