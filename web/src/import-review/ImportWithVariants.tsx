import { useQueries, useQueryClient } from '@tanstack/react-query';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { apiError, checkServer } from '../api/errors';
import {
  getGetImportQueryOptions,
  getImport,
  saveImport,
  saveImportWithVariations,
} from '../api/generated/recipeasy';
import type { ImportJobOut, ScalingFlagOut, UnitOut } from '../api/generated/recipeasy.schemas';
import type { SavedState } from '../pages/RecipeViewPage';
import { sentence, toRequest } from '../recipe-form/draft';
import type { TakenNames } from '../recipe-form/names';
import { withTagKinds } from '../recipe-form/tagChoices';
import { useKnownTags } from '../recipe-form/useKnownTags';
import { useUnsavedChangesWarning } from '../recipe-form/useUnsavedChangesWarning';
import { isolated } from '../text';
import { useVariantNames } from '../variant/useVariantNames';
import { FRESH, forgetChoices, useChoices } from './choices';
import { RECIPE_CARD_ID, recipeReviewPath, variantCardId } from './paths';
import { reviewFromImport, savingErrors } from './review';
import { importSaveBody } from './stepPhotos';
import { type KnownNames, rememberAliases } from './useAliasOffers';
import { afterSaving } from './needingDetails';
import { useProposals } from './useProposals';
import { IMPORT_CHANGED } from './useSaveProgress';
import { VariantCard } from './VariantCard';
import type { EditorState } from './VariantDraftEditor';
import {
  type BatchItem,
  batchBody,
  batchNeeds,
  counted,
  failureText,
  type FoundVariant,
  pairQuestions,
  problemText,
  proposalSignature,
  usesVariants,
} from './variantProposal';

/** The import and the card the cook last went to a review from: coming back, they are where they left. */
let leftAt: { importId: string; card: string } | null = null;

const EDITS_TEXT: Record<Exclude<EditorState, 'kept'>, string> = {
  saving: 'Keeping your changes…',
  refused: 'Your last change is not kept yet',
  changed: 'A variant was changed elsewhere: reload it, or keep yours',
};

function goTo(card: string) {
  const target = document.getElementById(card);
  target?.scrollIntoView?.({ block: 'start' });
  target?.focus({ preventScroll: true });
}

/**
 * An import that came with variants, on one page (#378): the recipe, reviewed on its own page, and each
 * variant with what it changes, what only the cook can say, and its own edits in place. One button saves
 * the recipe and the ticked variants, all or none. Everything is kept as it is changed: what is typed in
 * the imports' drafts, on the server, and the cook's choices on this device (choices.ts).
 */
export function ImportWithVariants({
  job,
  variants,
  names,
  recipeTitles,
  taken,
  known,
  units,
  focusHeading = false,
}: {
  job: ImportJobOut;
  variants: readonly FoundVariant[];
  /** Focus starts at the heading when no card is named: the button that led here is gone. */
  focusHeading?: boolean;
  /** The catalogue's ingredients by id. */
  names: ReadonlyMap<string, string>;
  recipeTitles: ReadonlyMap<string, string>;
  taken: TakenNames;
  known: KnownNames;
  units: readonly UnitOut[];
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { tags } = useKnownTags();
  const choices = useChoices();
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  // A save got no answer, nor did asking whether it went through: how to ask again.
  const [unknown, setUnknown] = useState<(() => Promise<void>) | null>(null);
  // One variant is edited at a time. What it has not stored yet holds the save, and is stored on leaving.
  const [editing, setEditing] = useState<string | null>(null);
  const [edits, setEdits] = useState<EditorState>('kept');
  const flushRef = useRef<() => Promise<boolean>>(async () => true);
  const allowLeaving = useUnsavedChangesWarning(edits !== 'kept', () => flushRef.current());
  const edit = async (id: string | null) => {
    if (await flushRef.current()) setEditing(id);
  };

  // Back at the card the cook left from, or the one a link names.
  const { hash } = useLocation();
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    const card = hash.slice(1) || (leftAt?.importId === job.id ? leftAt.card : '');
    leftAt = null;
    if (card === '' && focusHeading) heading.current?.focus();
    else goTo(card);
  }, [hash, job.id, focusHeading]);

  const drafts = useQueries({
    queries: variants.map((variant) => getGetImportQueryOptions(variant.id)),
  });
  const variantNames = useVariantNames(drafts.some(({ data }) => usesVariants(data?.draft)));
  const proposals = useProposals(
    variants.map(({ id }, i) => {
      const draft = drafts[i]?.data;
      const kept = choices[id];
      return {
        id,
        version: `${job.updated_at} ${draft?.updated_at}`,
        job: draft,
        against: draft === undefined ? null : { base_import_id: job.id },
        // Pairings made against a saved recipe picked on its own page are not for this base.
        stored: kept?.base == null ? (kept?.pairs ?? []) : [],
        tags: kept?.tags ?? [],
      };
    }),
  );
  const shown = variants.map((variant, i) => {
    const kept = choices[variant.id] ?? FRESH;
    const variantJob = drafts[i]?.data;
    const { data, plain, pairs, pairsRefused, working, error, dropped } = proposals[i]!;
    // Compared as the draft is now: an edit just stored is not in the proposal yet.
    const current = data !== undefined && data.draft_updated_at === variantJob?.updated_at;
    const loading = working || (drafts[i]?.isFetching ?? false);
    const questions =
      current && plain?.draft_updated_at === data.draft_updated_at && variantJob?.draft
        ? pairQuestions(plain, data, pairs, variantJob.draft, names, recipeTitles, variantNames)
        : [];
    const item: BatchItem = {
      id: variant.id,
      title: variant.title,
      ticked: kept.ticked,
      name: data?.name ?? '',
      proposal: loading || !current ? null : data,
      failed:
        error !== null
          ? 'changes'
          : loading
            ? null
            : variantJob?.draft == null || !current
              ? 'draft'
              : null,
      dropped,
      acknowledged:
        data !== undefined && dropped === 0 && kept.accepted === proposalSignature(data),
      open: questions.filter((question) => question.answer === null).length,
      editing: editing === variant.id,
    };
    return {
      item,
      questions,
      job: variantJob,
      proposal: current ? data : undefined,
      pairs,
      pairsRefused,
      stored: kept.base === null ? kept.pairs : [],
    };
  });
  const items = shown.map(({ item }) => item);
  const ticked = items.filter((item) => item.ticked);

  // The recipe as its review would open it, to say what it needs and to save it alone.
  const base = useMemo(
    () => reviewFromImport(job.draft, names, job.offered_recipes, recipeTitles),
    [job.draft, job.offered_recipes, names, recipeTitles],
  );
  const basePhotos = { placement: base.review.photos, suggested: job.step_photos ?? [] };
  const baseErrors = Object.keys(
    savingErrors(base.review, base.draft, base.draft, basePhotos, taken),
  ).length;
  // What the server would refuse it for, which its form may not know.
  const refused = shown.find(({ proposal }) => proposal)?.proposal?.base.problems ?? [];
  const baseNeeds = Math.max(baseErrors, refused.length);
  const reading = job.extraction.state === 'running';

  const needs = batchNeeds(items);
  // `passing`: over by itself in a moment, after every edit; seen, but not announced.
  const reasons: { text: string; card?: string; passing?: boolean }[] = [
    ...(reading ? [{ text: 'A model is reading this import again…' }] : []),
    ...(baseNeeds > 0
      ? [{ text: `The recipe: ${counted(baseNeeds, 'thing')} to do`, card: RECIPE_CARD_ID }]
      : []),
    ...(edits === 'kept'
      ? []
      : [
          {
            text: EDITS_TEXT[edits],
            card: edits === 'saving' ? undefined : variantCardId(editing ?? ''),
            passing: edits === 'saving',
          },
        ]),
    ...ticked.flatMap((item) => {
      const need = needs[item.id];
      return need === undefined
        ? []
        : [
            {
              text: `${isolated(item.name || item.title)}: ${need}`,
              card:
                item.proposal === null && item.failed === null ? undefined : variantCardId(item.id),
              passing: item.proposal === null && item.failed === null,
            },
          ];
    }),
  ];

  const summary =
    (reasons.length > 1 ? `${reasons.length} things to do first. ` : '') + (reasons[0]?.text ?? '');
  const [announced, setAnnounced] = useState('');
  if (!reasons.some((reason) => reason.passing) && summary !== announced) setAnnounced(summary);

  /** Saved, here or by a request whose answer was lost: on to its new ingredients (#532), or the recipe. */
  const leave = async (
    recipeId: string,
    warnings: readonly ScalingFlagOut[],
    saved: readonly string[],
  ) => {
    allowLeaving();
    const state: SavedState = {
      recipeId,
      overused: warnings.filter((flag) => flag.reason === 'portion_overused'),
    };
    // Leave first: refreshed now, this import would read as saved and replace the page mid-way.
    void navigate(await afterSaving(queryClient, job.id, recipeId), { state });
    forgetChoices(saved);
    void queryClient.invalidateQueries();
  };

  const save = async () => {
    setSaving(true);
    setFailure(null);
    setUnknown(null);
    const saved = [job.id, ...ticked.map((item) => item.id)];
    const kept: string[] = [];
    let putBack: (() => Promise<void>) | undefined;
    const nothingSaved = async (why: string) => {
      await putBack?.();
      setFailure(['Nothing was saved.', why, ...kept].join(' '));
      setSaving(false);
      // A draft changed or saved in another window: show it as it is now.
      for (const id of saved)
        void queryClient.invalidateQueries({ queryKey: getGetImportQueryOptions(id).queryKey });
    };
    try {
      const aliases = saved.flatMap((id) =>
        (choices[id]?.aliases ?? []).map((alias) => ({ ...alias, lineKey: id })),
      );
      putBack = await rememberAliases(aliases, (_line, text) => kept.push(text));
    } catch (error) {
      await nothingSaved(failureText(error));
      return;
    }
    try {
      const recipe =
        ticked.length > 0
          ? (await saveImportWithVariations(job.id, batchBody(items))).recipe
          : await saveImport(job.id, { ...baseBody(), updated_at: job.updated_at });
      await leave(recipe.id, recipe.warnings, saved);
    } catch (error) {
      const { status, code } = apiError(error);
      if (status !== undefined) {
        await nothingSaved(
          code === IMPORT_CHANGED
            ? 'The recipe was changed elsewhere: it is shown as it is now.'
            : failureText(error, (index) => (ticked[index] ? `${ticked[index].title}: ` : '')),
        );
        return;
      }
      // No answer: it may have been saved all the same. The import itself says so.
      const look = async () => {
        setSaving(true);
        try {
          const now = await getImport(job.id);
          if (now.status === 'saved' && now.recipe_id !== null)
            await leave(now.recipe_id, [], saved);
          else {
            setUnknown(null);
            await nothingSaved(checkServer('There was no answer'));
          }
        } catch {
          setUnknown(() => look);
          setSaving(false);
        }
      };
      await look();
    }
  };
  /** As its review saves it: "Save recipe" there and here send the same. */
  function baseBody() {
    const draft = withTagKinds(base.draft, tags);
    return importSaveBody(
      toRequest(draft),
      draft.steps,
      basePhotos.placement,
      basePhotos.suggested,
    );
  }

  const title = job.draft?.title?.trim() || 'Untitled recipe';
  const lines = job.draft?.lines?.length ?? 0;
  const steps = job.draft?.steps?.length ?? 0;
  return (
    <div className="import-bundle" inert={saving}>
      <p className="back">
        <Link to="/imports">All imports</Link>
      </p>
      <h1 ref={heading} tabIndex={-1}>
        <bdi>{title}</bdi>
      </h1>
      <section className="bundle-card" aria-labelledby="bundle-recipe">
        <div className="bundle-card-head">
          <div>
            <h2 id="bundle-recipe">The recipe</h2>
            <p className="muted">
              {counted(lines, 'ingredient')}, {counted(steps, 'step')}
              {baseNeeds > 0 && (
                <>
                  {' '}
                  ·{' '}
                  <strong className="needs-you">
                    {counted(baseNeeds, 'thing')} {baseNeeds === 1 ? 'needs' : 'need'} you
                  </strong>
                </>
              )}
            </p>
          </div>
          <Link
            id={RECIPE_CARD_ID}
            to={recipeReviewPath(job.id)}
            className="button"
            onClick={() => {
              leftAt = { importId: job.id, card: RECIPE_CARD_ID };
            }}
          >
            Review <span className="sr-only">the recipe</span>
          </Link>
        </div>
        {/* What the reading says of this draft, as its review shows it: seen before the save below. */}
        {job.draft_problem && (
          <p className="notice notice-warning">{sentence(job.draft_problem)}</p>
        )}
        {baseErrors === 0 && refused.length > 0 && (
          <ul className="small">
            {refused.map((problem, i) => (
              <li key={i}>{problemText(problem, job.draft)}</li>
            ))}
          </ul>
        )}
      </section>

      <h2>Variants found with it ({variants.length})</h2>
      <ul className="bundle-variants">
        {shown.map(
          ({ item, questions, job: variantJob, proposal, pairs, pairsRefused, stored }) => (
            <VariantCard
              key={item.id}
              item={item}
              need={needs[item.id]}
              questions={questions}
              job={variantJob}
              proposal={proposal}
              pairs={pairs}
              pairsRefused={pairsRefused}
              stored={stored}
              base={base.draft}
              names={names}
              recipeTitles={recipeTitles}
              known={known}
              units={units}
              editing={editing === item.id}
              onEdit={(on) => edit(on ? item.id : null)}
              onEditorState={setEdits}
              flushRef={flushRef}
              onOpenReview={() => {
                leftAt = { importId: job.id, card: variantCardId(item.id) };
              }}
            />
          ),
        )}
      </ul>
      <p className="muted small">
        Untick a variant to leave it out: it stays in review. Your progress is kept as you go.
      </p>

      <div className="bundle-actions">
        <p role="status" className="sr-only">
          {announced}
        </p>
        <div>
          {reasons[0] !== undefined && (
            <p>
              {reasons.length > 1 && `${reasons.length} things to do first. `}
              {reasons[0].card === undefined ? (
                reasons[0].text
              ) : (
                <button
                  type="button"
                  className="button quiet"
                  onClick={() => goTo(reasons[0]!.card!)}
                >
                  {reasons[0].text}
                </button>
              )}
            </p>
          )}
        </div>
        {unknown && (
          <p role="alert" className="notice notice-error">
            The server did not answer, so it is not known whether this was saved.{' '}
            <button type="button" className="button quiet" onClick={() => void unknown()}>
              Check again
            </button>
          </p>
        )}
        {failure && (
          <p role="alert" className="notice notice-error">
            {failure}
          </p>
        )}
        <div className="bundle-buttons">
          <button
            type="button"
            className="button primary"
            disabled={reasons.length > 0 || saving}
            onClick={() => void save()}
          >
            {saving
              ? 'Saving…'
              : ticked.length === 0
                ? 'Save recipe'
                : `Save recipe and ${counted(ticked.length, 'variant')}`}
          </button>
          <Link to="/imports" className="button">
            Later
          </Link>
        </div>
      </div>
    </div>
  );
}
