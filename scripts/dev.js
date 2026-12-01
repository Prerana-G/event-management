import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const apiEntry = fileURLToPath(new URL('../server/index.js', import.meta.url));
const viteEntry = fileURLToPath(new URL('./bin/vite.js', import.meta.resolve('vite/package.json')));
const services = [
  spawn(process.execPath, [apiEntry], { stdio: 'inherit' }),
  spawn(process.execPath, [viteEntry, ...process.argv.slice(2)], { stdio: 'inherit' }),
];

let stopping = false;
function stop(exitCode) {
  if (stopping) return;
  stopping = true;
  process.exitCode = exitCode;
  for (const child of services) child.kill('SIGTERM');
  // A pending API request can delay graceful shutdown.
  setTimeout(() => {
    for (const child of services) {
      if (child.exitCode === null && child.signalCode === null) child.kill('SIGKILL');
    }
  }, 5000).unref();
}

for (const child of services) {
  child.once('error', error => {
    console.error(error.message);
    stop(1);
  });
  child.once('exit', (code, signal) => stop(code ?? (signal ? 1 : 0)));
}
process.once('SIGINT', () => stop(130));
process.once('SIGTERM', () => stop(143));
