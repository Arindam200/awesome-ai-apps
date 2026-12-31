/** Float32 vectors stored as SQLite BLOBs. Float32 halves the size and is plenty for cosine similarity. */

export function encodeVector(vector: readonly number[]): Uint8Array {
  const floats = Float32Array.from(vector);
  return new Uint8Array(floats.buffer, floats.byteOffset, floats.byteLength);
}

export function decodeVector(blob: Uint8Array): number[] {
  if (blob.byteLength % 4 !== 0) {
    throw new Error(`Corrupt vector blob: ${blob.byteLength} bytes is not a multiple of 4`);
  }
  // Copy into an aligned buffer: SQLite may hand back a view at any byte offset.
  const aligned = new Uint8Array(blob.byteLength);
  aligned.set(blob);
  return Array.from(new Float32Array(aligned.buffer));
}
