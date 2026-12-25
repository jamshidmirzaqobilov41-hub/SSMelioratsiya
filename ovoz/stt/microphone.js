class SpeechInput extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / 16_000;
    this.position = 0;
    this.last = 0;
    this.lastFiltered = 0;
    this.samples = [];
    this.finished = false;
    this.port.onmessage = () => {
      this.finished = true;
      this.send();
      this.port.postMessage(null);
    };
  }

  send() {
    if (!this.samples.length) return;
    const chunk = Float32Array.from(this.samples);
    this.samples = [];
    this.port.postMessage(chunk, [chunk.buffer]);
  }

  process(inputs) {
    if (this.finished) return false;
    const input = inputs[0][0];
    if (!input?.length) return true;

    // Smooth high-rate inputs before resampling to the model's 16 kHz.
    const filtered = new Float32Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const before = i ? input[i - 1] : this.last;
      const after = input[i + 1] ?? input[i];
      filtered[i] = this.step >= 2 ? (before + input[i] + after) / 3 : input[i];
    }

    let position = this.position;
    while (position < input.length - 1) {
      const index = Math.floor(position);
      const left = index < 0 ? this.lastFiltered : filtered[index];
      const fraction = position - index;
      this.samples.push(left + (filtered[index + 1] - left) * fraction);
      position += this.step;
    }
    this.position = position - input.length;
    this.last = input.at(-1);
    this.lastFiltered = filtered.at(-1);
    if (this.samples.length >= 640) this.send();
    return true;
  }
}

registerProcessor('speech-input', SpeechInput);
