class YoshithaCapture extends AudioWorkletProcessor {
  constructor(options) {
    super()
    this.outputRate = options.processorOptions.rate
    this.buffer = new ArrayBuffer(this.outputRate / 25)
    this.view = new DataView(this.buffer)
    this.position = this.period = this.weighted = this.energy = 0
  }

  process(inputs) {
    const samples = inputs[0]?.[0]
    if (!samples) return true
    for (const sample of samples) {
      let remaining = this.outputRate
      while (remaining > 0) {
        const weight = Math.min(remaining, sampleRate - this.period)
        this.period += weight
        this.weighted += sample * weight
        remaining -= weight
        if (this.period === sampleRate) {
          const filtered = Math.max(-1, Math.min(1, this.weighted / sampleRate))
          this.view.setInt16(this.position, filtered * 32767, true)
          this.energy += filtered ** 2
          this.position += 2
          this.period = this.weighted = 0
          if (this.position === this.buffer.byteLength) {
            this.port.postMessage({ pcm: this.buffer, level: Math.sqrt(this.energy / (this.position / 2)) }, [this.buffer])
            this.buffer = new ArrayBuffer(this.outputRate / 25)
            this.view = new DataView(this.buffer)
            this.position = this.energy = 0
          }
        }
      }
    }
    return true
  }
}

registerProcessor('yoshitha-capture', YoshithaCapture)
