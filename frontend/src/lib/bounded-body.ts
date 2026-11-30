/** Limits decoded bytes, independent of Content-Length and transport framing. */
export class BodyLimitError extends Error {
  readonly status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

export async function boundedBody(
  stream: ReadableStream<Uint8Array> | null,
  contentLength: string | null,
  maxBytes: number,
  timeoutMs: number,
): Promise<ArrayBuffer> {
  if (contentLength !== null && (!/^\d+$/.test(contentLength) || !Number.isSafeInteger(Number(contentLength)))) {
    throw new BodyLimitError(400, "Invalid Content-Length");
  }
  if (contentLength !== null && Number(contentLength) > maxBytes) throw new BodyLimitError(413, "Body exceeds limit");
  const reader = stream?.getReader();
  if (!reader) {
    if (contentLength !== null && Number(contentLength) !== 0) throw new BodyLimitError(400, "Body length mismatch");
    return new ArrayBuffer(0);
  }
  const chunks: Uint8Array[] = [];
  let total = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new BodyLimitError(408, "Body read timed out")), timeoutMs);
  });
  try {
    while (true) {
      const chunk = await Promise.race([reader.read(), deadline]);
      if (chunk.done) break;
      total += chunk.value.byteLength;
      if (total > maxBytes) throw new BodyLimitError(413, "Body exceeds limit");
      chunks.push(chunk.value);
    }
    if (contentLength !== null && total !== Number(contentLength)) throw new BodyLimitError(400, "Body length mismatch");
    const result = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) { result.set(chunk, offset); offset += chunk.byteLength; }
    return result.buffer;
  } catch (error) {
    // A hostile stream's cancel promise must not extend the deadline.
    void reader.cancel().catch(() => {});
    throw error;
  } finally {
    clearTimeout(timer);
    reader.releaseLock();
  }
}
