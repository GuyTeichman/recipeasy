import { apiError, checkServer } from '../api/errors';
import { sentence } from '../recipe-form/draft';

/**
 * What a refused capture tells the cook: the server's reason (a 422's messages, or its detail), or
 * what the status means when it gives none (an over-size body may be refused before the app sees it).
 */
export function captureError(error: unknown): string {
  const { status, detail, problems } = apiError(error);
  if (problems !== null && problems.length > 0) {
    return problems.map((item) => sentence(item.msg)).join(' ');
  }
  if (detail !== null) return sentence(detail);
  if (status === 413) return 'The file is too large: a PDF may be up to 64 MiB, a photo 10 MiB.';
  if (status === 415) return 'Only a PDF, or a JPEG, PNG or WebP photo, can be imported.';
  return checkServer('Could not import it');
}
