import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type {
  Draft,
  DraftLine,
  ImportPageOut,
  ImportPagesOut,
} from '../api/generated/recipeasy.schemas';
import { importJob } from '../test/builders';
import { fakeApi } from '../test/fakeApi';
import { renderApp } from '../test/render';
import { UNITS } from '../test/units';

/** An invented shortbread booklet: page 1 text, page 2 a scan, page 3 blank, page 4 text, page 5 neither. */
const PAGE_1 = 'Invented sesame shortbread\n200 g plain flour\n60 g sweet rice flour';
const PAGE_4 = 'Heat the oven to 160 C.\n60 g sweet rice flour, for dusting';
const page = (number: number, fields: Partial<ImportPageOut>): ImportPageOut => ({
  number,
  kind: 'text',
  text: '',
  picture_url: null,
  ...fields,
});
const BOOKLET: ImportPagesOut = {
  problem: null,
  pages: [
    page(1, { text: PAGE_1 }),
    page(2, { kind: 'scan', picture_url: '/api/imports/j1/pages/2/picture' }),
    page(3, { kind: 'blank' }),
    page(4, { text: PAGE_4 }),
    page(5, { kind: 'unread' }),
  ],
};

const read = (text: string, line: Partial<DraftLine>): DraftLine => ({
  text,
  confidence: { quantity: 'medium', unit: 'medium', name: 'medium', ingredient: 'medium' },
  ...line,
});
const shortbread = (): Draft => ({
  title: 'Invented sesame shortbread',
  confidence: { title: 'medium' },
  lines: [
    read('200 g plain flour', {
      quantity_text: '200 g',
      quantity: 200,
      unit: 'g',
      name: 'plain flour',
    }),
    read('60 g sweet rice flour', {
      quantity_text: '60 g',
      quantity: 60,
      unit: 'g',
      name: 'rice flour',
    }),
    read('60 g sweet rice flour, for dusting', {
      quantity_text: '60 g',
      quantity: 60,
      unit: 'g',
      name: 'rice flour',
    }),
    read('2 tbsp black sesame paste', { quantity_text: '2 tbsp', quantity: 2, unit: 'tbsp' }),
  ],
  steps: [{ text: 'Bake it.', confidence: { text: 'medium' } }],
});

function open(pages: ImportPagesOut | [number, unknown] = BOOKLET) {
  const job = importJob({
    original_name: 'shortbread-booklet.pdf',
    draft: shortbread(),
    updated_at: '2026-12-01T10:00:00Z',
  });
  const calls = fakeApi({
    'GET /api/units': () => [200, UNITS],
    'GET /api/ingredients': () => [200, []],
    'GET /api/recipes': () => [200, []],
    'GET /api/imports': () => [200, []],
    'GET /api/imports/j1': () => [200, job],
    'GET /api/imports/j1/pages': () => (Array.isArray(pages) ? pages : [200, pages]),
    'GET /api/quantity-text': () => [200, { quantity: null, problem: null }],
    'POST /api/quantity-checks': () => [
      200,
      { flour_g: null, checked: [], not_checked_reason: null, hints: [], unweighed: [] },
    ],
  });
  renderApp('/imports/j1');
  return calls;
}

/** The Original beside the form (on a phone it is hidden, and the sheet shows it instead). */
const beside = () => screen.findByRole('region', { name: 'Original' });
const line = (n: number) => screen.getByRole('listitem', { name: `Ingredient ${n}` });

describe('a PDF original, page by page (#344)', () => {
  it('shows a page with text as its text, marked as its page, and the next page as its picture', async () => {
    open();
    const original = await beside();
    const text = await within(original).findByLabelText('The original’s text');
    expect(text).toHaveTextContent(/^Page 1Invented sesame shortbread 200 g plain flour/);
    expect(within(original).getByText('Page 1 of 5')).toBeVisible();
    expect(within(original).queryByRole('button', { name: /Page 0/ })).toBeNull();
    expect(within(original).getByRole('link', { name: 'Download the PDF' })).toHaveAttribute(
      'href',
      '/api/imports/j1/original',
    );

    fireEvent.click(within(original).getByRole('button', { name: 'Page 2' }));
    const picture = within(original).getByRole('img', { name: 'Page 2, a scanned page' });
    expect(picture).toHaveAttribute('src', '/api/imports/j1/pages/2/picture');
    expect(within(original).queryByLabelText('The original’s text')).toBeNull();
    expect(within(original).getByText('Page 2 of 5')).toBeVisible();

    fireEvent.click(within(original).getByRole('button', { name: 'Page 3' }));
    expect(within(original).getByText('Page 3 is blank.')).toBeVisible();
    fireEvent.click(within(original).getByRole('button', { name: 'Page 4' }));
    expect(within(original).getByLabelText('The original’s text')).toHaveTextContent(
      'Page 4Heat the oven to 160 C.',
    );
    fireEvent.click(within(original).getByRole('button', { name: 'Page 5' }));
    expect(
      within(original).getByText(
        'Nothing on page 5 could be read as text or as a picture: download the PDF to see it.',
      ),
    ).toBeVisible();
    expect(within(original).queryByRole('button', { name: 'Page 6' })).toBeNull();
    fireEvent.click(within(original).getByRole('button', { name: 'Page 4' }));
    expect(within(original).getByText('Page 4 of 5')).toBeVisible();
  });

  it('says so when a scan’s picture cannot be shown', async () => {
    open();
    const original = await beside();
    await within(original).findByLabelText('The original’s text');
    fireEvent.click(within(original).getByRole('button', { name: 'Page 2' }));
    fireEvent.error(within(original).getByRole('img', { name: 'Page 2, a scanned page' }));
    expect(
      within(original).getByText(
        'The picture of page 2 could not be shown: download the PDF to see it.',
      ),
    ).toBeVisible();
    expect(within(original).queryByRole('img')).toBeNull();
  });

  it('opens the sheet at the page of the line worked on, with the line marked', async () => {
    open();
    await screen.findByLabelText('Title');
    // The second "60 g sweet rice flour" line reads differently: it is the one on page 4.
    fireEvent.focus(within(line(3)).getAllByRole('button')[0]!);
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Show source' }));
    const sheet = screen.getByRole('dialog', { name: 'Original' });
    await waitFor(() =>
      expect(sheet.querySelector('mark')).toHaveTextContent('60 g sweet rice flour, for dusting'),
    );
    expect(within(sheet).getByText('Page 4 of 5')).toBeVisible();
    expect(within(sheet).queryByText(/The line you are on/)).toBeNull();
    // Away from its page, the line is not marked; back on it, it is again.
    fireEvent.click(within(sheet).getByRole('button', { name: 'Page 3' }));
    expect(sheet.querySelector('mark')).toBeNull();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Page 4' }));
    expect(sheet.querySelector('mark')).toHaveTextContent('60 g sweet rice flour, for dusting');
  });

  it('names the line above the pages when no page has it as written', async () => {
    open();
    await screen.findByLabelText('Title');
    fireEvent.focus(within(line(4)).getAllByRole('button')[0]!);
    fireEvent.click(screen.getByRole('button', { name: 'More actions' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Show source' }));
    const sheet = screen.getByRole('dialog', { name: 'Original' });
    await within(sheet).findByLabelText('The original’s text');
    expect(within(sheet).getByText(/The line you are on/)).toHaveTextContent(
      'The line you are on: 2 tbsp black sesame paste',
    );
    expect(within(sheet).getByText('Page 1 of 5')).toBeVisible();
  });

  it('says why when the PDF’s pages cannot be read, and keeps the download', async () => {
    open({ problem: 'the PDF is encrypted', pages: [] });
    const original = await beside();
    expect(
      await within(original).findByText(
        'Its pages cannot be shown here (the PDF is encrypted): download the PDF to see it.',
      ),
    ).toBeVisible();
    expect(within(original).getByRole('link', { name: 'Download the PDF' })).toBeVisible();
    expect(within(original).queryByText(/of \d+$/)).toBeNull();
  });

  it('says so when the pages could not be loaded, and keeps the download', async () => {
    open([404, { detail: 'the original of import j1 is missing' }]);
    const original = await beside();
    expect(await within(original).findByRole('alert')).toHaveTextContent(
      'Could not load the PDF’s pages.',
    );
    expect(within(original).getByRole('link', { name: 'Download the PDF' })).toBeVisible();
  });

  it('shows a one-page PDF with no page arrows', async () => {
    open({ problem: null, pages: [page(1, { text: PAGE_1 })] });
    const original = await beside();
    await within(original).findByLabelText('The original’s text');
    expect(within(original).queryByRole('button')).toBeNull();
    expect(within(original).queryByText('Page 1 of 1')).toBeNull();
  });
});
