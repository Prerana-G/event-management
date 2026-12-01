import { rm } from 'node:fs/promises';

export default async function cleanup({ metadata }) {
  await rm(metadata.databaseDirectory, { recursive: true, force: true });
}
