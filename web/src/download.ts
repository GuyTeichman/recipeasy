/** Start downloading `url`, an attachment, the way a link with `download` does: the page stays where it is. */
export function download(url: string): void {
  const link = document.createElement('a');
  link.href = url;
  link.download = '';
  link.click();
}
