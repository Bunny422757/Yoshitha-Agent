import captureUrl from './capture.worklet.js?url'

export class VoiceAudio {
  readonly context = new AudioContext({ latencyHint: 'interactive' })
  private gain = this.context.createGain()
  private sources = new Set<AudioBufferSourceNode>()
  private nextTime = 0
  private source?: MediaStreamAudioSourceNode
  private capture?: AudioWorkletNode
  private monitor?: GainNode
  private stream?: MediaStream
  private closed = false

  constructor() { this.gain.connect(this.context.destination) }

  async enableMicrophone() {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error('Microphone capture requires HTTPS or a loopback address such as 127.0.0.1.')
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: {
      channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: false,
    } })
    if (this.closed) { stream.getTracks().forEach(track => track.stop()); throw new Error('Session closed.') }
    this.stream = stream
  }

  async captureFrames(rate: number, onFrame: (pcm: ArrayBuffer, level: number) => void) {
    if (!this.stream || this.closed) return
    await this.context.audioWorklet.addModule(captureUrl)
    if (this.closed || !this.stream) return
    this.capture = new AudioWorkletNode(this.context, 'yoshitha-capture', {
      channelCount: 1, processorOptions: { rate },
    })
    this.source = this.context.createMediaStreamSource(this.stream)
    this.monitor = this.context.createGain()
    this.monitor.gain.value = 0
    this.source.connect(this.capture).connect(this.monitor).connect(this.context.destination)
    this.capture.port.onmessage = (event: MessageEvent<{pcm: ArrayBuffer; level: number}>) => {
      onFrame(event.data.pcm, event.data.level)
    }
  }

  pauseMicrophone(paused: boolean) { this.stream?.getAudioTracks().forEach(track => { track.enabled = !paused }) }

  volume(value: number) { this.gain.gain.setTargetAtTime(value, this.context.currentTime, 0.01) }

  play(bytes: ArrayBuffer, rate: number) {
    if (bytes.byteLength < 2 || bytes.byteLength % 2) return undefined
    const buffer = this.context.createBuffer(1, bytes.byteLength / 2, rate)
    const pcm = new DataView(bytes)
    const output = buffer.getChannelData(0)
    for (let i = 0; i < output.length; i++) output[i] = pcm.getInt16(i * 2, true) / 32768
    const source = this.context.createBufferSource()
    source.buffer = buffer
    source.connect(this.gain)
    const start = Math.max(this.nextTime, this.context.currentTime + (this.sources.size ? .008 : .035))
    if (start - this.context.currentTime > 12) { source.disconnect(); return undefined }
    this.sources.add(source)
    source.onended = () => { this.sources.delete(source); source.disconnect() }
    this.nextTime = start + buffer.duration
    source.start(start)
    const clock = this.context.getOutputTimestamp()
    if (clock.performanceTime && clock.contextTime) {
      return Math.max(0, clock.performanceTime + (start - clock.contextTime) * 1000 - performance.now())
    }
    return (start - this.context.currentTime + this.context.baseLatency) * 1000
  }

  tailMs() { return Math.max(0, this.nextTime - this.context.currentTime) * 1000 }

  clearPlayback() {
    this.sources.forEach(source => { source.onended = null; source.stop(); source.disconnect() })
    this.sources.clear()
    this.nextTime = 0
  }

  close() {
    if (this.closed) return
    this.closed = true
    this.clearPlayback()
    if (this.capture) { this.capture.port.onmessage = null; this.capture.port.close(); this.capture.disconnect() }
    this.source?.disconnect()
    this.monitor?.disconnect()
    this.stream?.getTracks().forEach(track => track.stop())
    void this.context.close().catch(() => {})
  }
}
