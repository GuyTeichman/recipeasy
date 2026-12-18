import type { ValidationError } from '../api/generated/recipeasy.schemas';
import { sentence } from '../recipe-form/draft';

/**
 * What a refused capture tells the cook: the server's reason (a 422's messages, or its detail), or
 * what the status means when it gives none (an over-size body may be refused before the app sees it).
 */
export function captureError(error: unknown): string {
  const { status, info } = (error ?? {}) as { status?: number; info?: { detail?: unknown } };
  const detail = info?.detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return (detail as ValidationError[]).map((item) => sentence(item.msg)).join(' ');
  }
  if (typeof detail === 'string' && detail.trim() !== '') return sentence(detail);
  if (status === 413) return 'The file is too large: a PDF may be up to 20 MiB, a photo 10 MiB.';
  if (status === 415) return 'Only a PDF, or a JPEG, PNG or WebP photo, can be imported.';
  return 'Could not import it. Check that the server is running, then try again.';
}
