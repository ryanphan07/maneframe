// A stand-in for llama-server, for the smoke check only (smoke.config.js). The app never imports it, and every line it
// returns says it is a test line, so nothing here can be mistaken for model output.
import http from 'node:http';

export const FAKE_LLM_PORT = 8099;

// The backend's user message says "These frames cover X s to Y s" and carries one image_url part per frame.
const completion = (request) => {
  const parts = request.messages.find((m) => m.role === 'user').content;
  const range = parts.map((p) => p.text || '').join(' ').match(/These frames cover ([\d.]+)s to ([\d.]+)s/);
  const [start, end] = [Number(range[1]), Number(range[2])];
  const frames = parts.filter((p) => p.type === 'image_url').length;
  const quips = [start + 1, start + 6]
    .filter((t, i) => i === 0 || t < end)
    .map((t) => ({ t, text: `Test line from the fake model: ${frames} frames received.` }));
  return {
    id: 'fake',
    object: 'chat.completion',
    created: 0,
    model: 'fake',
    choices: [{ index: 0, finish_reason: 'stop', message: { role: 'assistant', content: JSON.stringify({ seen: 'Test reply.', quips }) } }],
  };
};

const route = (method, url, body) => {
  if (method === 'GET' && url === '/health') return { status: 'ok' };
  if (method === 'GET' && url === '/v1/models') return { object: 'list', data: [{ id: 'fake', object: 'model' }] };
  if (method === 'POST' && url === '/v1/chat/completions') return completion(JSON.parse(body));
  return null;
};

// Resolves to a function that stops the server.
export const startFakeLlm = () => new Promise((resolve, reject) => {
  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on('data', (chunk) => chunks.push(chunk));
    req.on('end', () => {
      let code = 200;
      let out;
      try {
        out = route(req.method, req.url, Buffer.concat(chunks).toString('utf8'));
        if (!out) [code, out] = [404, { error: 'not found' }];
      } catch (error) {
        [code, out] = [400, { error: `fake model could not read the request: ${error.message}` }];
      }
      res.writeHead(code, { 'content-type': 'application/json' });
      res.end(JSON.stringify(out));
    });
  });
  server.on('error', reject);
  server.listen(FAKE_LLM_PORT, '127.0.0.1', () => resolve(() => new Promise((done) => {
    server.close(done);
    server.closeAllConnections(); // the backend keeps its connection open
  })));
});
