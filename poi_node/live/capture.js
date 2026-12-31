// Runs on the audio thread: passes microphone samples to the page in blocks of about 40 ms.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(Math.round(sampleRate / 25));
    this.used = 0;
  }
  process([input]) {
    const samples = input[0];
    if (!samples) return true;
    for (let i = 0; i < samples.length; i++) {
      this.block[this.used++] = samples[i];
      if (this.used === this.block.length) {
        this.port.postMessage(this.block);
        this.used = 0;
      }
    }
    return true;
  }
}
registerProcessor('capture', Capture);
