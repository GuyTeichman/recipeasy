/**
 * An in-memory stand-in for a Cache Storage cache, for tests: keys are path + query, as the app
 * requests them. Only the methods the offline code uses.
 */
export class FakeCache {
  readonly entries = new Map<string, Response>();
  /** Throw a QuotaExceededError on every put once this many entries are stored. */
  quota = Infinity;

  private static key(request: RequestInfo | URL): string {
    const url = new URL(
      request instanceof Request ? request.url : String(request),
      'http://app.test',
    );
    return url.pathname + url.search;
  }

  async match(request: RequestInfo | URL): Promise<Response | undefined> {
    return this.entries.get(FakeCache.key(request))?.clone();
  }

  async put(request: RequestInfo | URL, response: Response): Promise<void> {
    const key = FakeCache.key(request);
    // Read the body now, as a real cache does, so the caller cannot use it twice.
    const body = await response.arrayBuffer();
    // Checked as it is written, after the body: puts made side by side (#412) each see the others.
    if (!this.entries.has(key) && this.entries.size >= this.quota) {
      throw new DOMException('Storage is full', 'QuotaExceededError');
    }
    this.entries.set(
      key,
      new Response(body, { status: response.status, headers: response.headers }),
    );
  }

  async delete(request: RequestInfo | URL): Promise<boolean> {
    return this.entries.delete(FakeCache.key(request));
  }

  async keys(): Promise<Request[]> {
    return [...this.entries.keys()].map((key) => new Request(new URL(key, 'http://app.test')));
  }

  /** The stored paths, sorted, for assertions. */
  paths(): string[] {
    return [...this.entries.keys()].sort();
  }

  async json(path: string): Promise<unknown> {
    return (await this.entries.get(path)?.clone().json()) as unknown;
  }

  /** Cast for code that takes a real Cache. */
  asCache(): Cache {
    return this as unknown as Cache;
  }
}
