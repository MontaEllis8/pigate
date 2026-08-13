/**
 * AudioWorklet Processor — 捕获麦克风 PCM，降采样到 16kHz，输出 Int16
 * 运行在独立音频线程，不阻塞 UI
 */
class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.inputSr = sampleRate;        // 硬件采样率（如 44100/48000）
    this.targetSr = 16000;            // ASR 期望 16kHz
    this.resampleRatio = this.inputSr / this.targetSr;
    this.resampleAcc = 0;             // 降采样累加器
    this.buffer = [];                 // 缓存的 Float32 chunks
    this.bufferFrames = 0;            // 已缓存帧数（16kHz）
    this.flushThreshold = 3200;       // 每 200ms 刷新一次 (16000 * 0.2)

    this.port.onmessage = (e) => {
      if (e.data === 'flush') {
        this.flush();
      }
    };
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input || input.length === 0) return true;

    // 降采样: 44100/48000 → 16000
    const outLen = Math.floor((this.resampleAcc + input.length) / this.resampleRatio);
    const dst = new Float32Array(outLen);
    let di = 0;

    for (let si = 0; si < input.length; si++) {
      this.resampleAcc++;
      while (this.resampleAcc >= this.resampleRatio && di < outLen) {
        // 线性插值取最近采样点
        dst[di++] = input[si];
        this.resampleAcc -= this.resampleRatio;
      }
    }

    if (di < outLen) {
      this.resampleAcc = 0;
    }

    if (di > 0) {
      this.buffer.push(dst.subarray(0, di));
      this.bufferFrames += di;
    }

    // 超过阈值时刷新
    if (this.bufferFrames >= this.flushThreshold) {
      this.flush();
    }

    return true; // 保持 processor 活跃
  }

  flush() {
    if (this.bufferFrames === 0) return;

    // 合并所有 chunk
    const merged = new Float32Array(this.bufferFrames);
    let offset = 0;
    for (const chunk of this.buffer) {
      merged.set(chunk, offset);
      offset += chunk.length;
    }

    // Float32 [-1,1] → Int16 little-endian
    const int16Buf = new ArrayBuffer(merged.length * 2);
    const view = new DataView(int16Buf);
    for (let i = 0; i < merged.length; i++) {
      const s = Math.max(-1, Math.min(1, merged[i]));
      view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
    }

    // 发送到主线程（转移所有权，零拷贝）
    this.port.postMessage(int16Buf, [int16Buf]);

    this.buffer = [];
    this.bufferFrames = 0;
  }
}

registerProcessor('capture-processor', CaptureProcessor);
