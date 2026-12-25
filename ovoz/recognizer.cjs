const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");
const { performance } = require("node:perf_hooks");

const root = process.argv[2];
const encoder = new TextEncoder();
const decoder = new TextDecoder();
let engine;

function withBytes(bytes, run) {
  const pointer = engine.tinyasr_alloc(bytes.length);
  try {
    new Uint8Array(engine.memory.buffer, pointer, bytes.length).set(bytes);
    return run(pointer);
  } finally {
    engine.tinyasr_dealloc(pointer, bytes.length);
  }
}

function readString(pointer) {
  const memory = new Uint8Array(engine.memory.buffer);
  return decoder.decode(memory.subarray(pointer, memory.indexOf(0, pointer)));
}

function append(text, words) {
  for (const word of words) {
    if (text && !word.join && !word.text.startsWith("\n") && !text.endsWith("\n")) text += " ";
    text += word.text;
  }
  return text;
}

async function main() {
  const wasm = fs.readFileSync(path.join(root, "tinyasr.wasm"));
  const weights = fs.readFileSync(path.join(root, "stt.tzf"));
  const vad = fs.readFileSync(path.join(root, "silero_vad.onnx"));
  ({ instance: { exports: engine } } = await WebAssembly.instantiate(wasm, {
    env: { now: () => performance.now() / 1000 },
  }));
  const model = withBytes(new Uint8Array(256), error => {
    const loaded = withBytes(weights, weightsPtr => withBytes(vad, vadPtr =>
      engine.tinyasr_load(weightsPtr, weights.length, vadPtr, vad.length, error, 256)));
    if (!loaded) throw new Error(readString(error) || "STT modelini yuklab bo‘lmadi");
    return loaded;
  });
  process.stdout.write('{"ready":true}\n');

  const lines = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  for await (const line of lines) {
    try {
      const { audio } = JSON.parse(line);
      const samples = Buffer.from(audio, "base64");
      if (!samples.length || samples.length % 4) throw new Error("Invalid PCM");
      const file = withBytes(encoder.encode("uz-Latn\0"), code =>
        withBytes(samples, pointer => engine.tinyasr_file_new(model, pointer, samples.length / 4, code, 1)));
      if (!file) throw new Error("STT transkripsiyasi boshlanmadi");
      let text = "";
      try {
        for (let words; (words = engine.tinyasr_file_next(file));) {
          text = append(text, JSON.parse(readString(words)));
        }
      } finally {
        engine.tinyasr_file_free(file);
      }
      process.stdout.write(JSON.stringify({ text: text.trim() }) + "\n");
    } catch (error) {
      process.stdout.write(JSON.stringify({ error: error.message }) + "\n");
    }
  }
}

main().catch(error => { process.stderr.write(`${error.message}\n`); process.exitCode = 1; });