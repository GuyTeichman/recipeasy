import { afterEach, describe, expect, it, vi } from 'vitest';
import { download } from './download';

describe('download', () => {
  afterEach(() => vi.restoreAllMocks());

  it('clicks a download link while it is in the document, then removes it', () => {
    const clicked: { href: string; download: string; inDocument: boolean }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      clicked.push({
        href: this.getAttribute('href') ?? '',
        download: this.download,
        inDocument: this.isConnected,
      });
    });
    download('/api/export');
    expect(clicked).toEqual([{ href: '/api/export', download: '', inDocument: true }]);
    expect(document.querySelector('a[href="/api/export"]')).toBeNull();
  });
});
