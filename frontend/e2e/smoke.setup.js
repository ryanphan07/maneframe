import { execSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startFakeLlm } from './fake-llm.js';

export default async function smokeSetup() {
  // The backend serves frontend/dist, so build it fresh. An empty VITE_API_BASE keeps the page calling the backend that
  // served it, whatever frontend/.env says: this check's backend is not on the usual port.
  execSync('npm run build', {
    cwd: path.join(path.dirname(fileURLToPath(import.meta.url)), '..'),
    stdio: 'inherit',
    env: { ...process.env, VITE_API_BASE: '' },
  });
  return startFakeLlm(); // Playwright calls the returned function as the teardown
}
