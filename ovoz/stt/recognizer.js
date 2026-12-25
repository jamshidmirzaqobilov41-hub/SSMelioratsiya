const encoder = new TextEncoder();
const decoder = new TextDecoder();
const beamWidth = 1;
let engine, model, session;

async function loadBytes(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return new Uint8Array(await response.arrayBuffer());
}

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
  const end = memory.indexOf(0, pointer);
  return decoder.decode(memory.subarray(pointer, end));
}

async function initialize() {
  const [{ instance }, weights, vad] = await Promise.all([
    WebAssembly.instantiateStreaming(fetch('tinyasr.wasm'), {
      env: { now: () => performance.now() / 1000 },
    }),
    loadBytes('stt.tzf'),
    loadBytes('silero_vad.onnx'),
  ]);
  engine = instance.exports;
  withBytes(new Uint8Array(256), error => {
    model = withBytes(weights, weightsPtr => withBytes(vad, vadPtr =>
      engine.tinyasr_load(weightsPtr, weights.length, vadPtr, vad.length, error, 256),
    ));
    if (!model) throw new Error(readString(error) || 'Model ochilmadi.');
  });
  postMessage({ type: 'ready' });
}

function publish(events) {
  if (events.length) postMessage({ type: 'events', events });
}

function freeSession() {
  if (session) engine.tinyasr_session_free(session);
  session = 0;
}

function start(language) {
  freeSession();
  session = withBytes(encoder.encode(language + '\0'), pointer =>
    engine.tinyasr_session_new(model, pointer, pointer, engine.tinyasr_clock(), beamWidth, 0),
  );
  if (!session) throw new Error('Tinglashni boshlab bo‘lmadi.');
}

function audio(samples) {
  if (!session || !samples.length) return;
  const result = withBytes(new Uint8Array(samples.buffer), pointer =>
    engine.tinyasr_session_push(session, pointer, samples.length),
  );
  publish(JSON.parse(readString(result)));
}

function finish() {
  if (session) publish(JSON.parse(readString(engine.tinyasr_session_finish(session))));
  freeSession();
  postMessage({ type: 'done' });
}

function transcribeFile(samples, language) {
  const file = withBytes(encoder.encode(language + '\0'), code =>
    withBytes(new Uint8Array(samples.buffer), pointer =>
      engine.tinyasr_file_new(model, pointer, samples.length, code, beamWidth),
    ),
  );
  if (!file) throw new Error('Audio yozuvni tahlil qilib bo‘lmadi.');
  try {
    for (let words; (words = engine.tinyasr_file_next(file));) {
      publish([{ type: 'commit', words: JSON.parse(readString(words)) }]);
    }
  } finally {
    engine.tinyasr_file_free(file);
  }
  postMessage({ type: 'done' });
}

function report(error) {
  freeSession();
  postMessage({ type: 'error', message: error.message });
}

onmessage = ({ data }) => {
  try {
    switch (data.type) {
      case 'start': start(data.language); break;
      case 'audio': audio(data.samples); break;
      case 'stop': finish(); break;
      case 'cancel': freeSession(); break;
      case 'file': transcribeFile(data.samples, data.language); break;
    }
  } catch (error) {
    report(error);
  }
};

initialize().catch(report);
