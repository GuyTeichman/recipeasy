import { useLayoutEffect, useRef } from 'react';
import { inputId } from '../recipe-form/formTools';

/** Focus the input a form path names (the recipe form's ids), or the button beside a picked item. */
export function focusInput(path: string) {
  const element = document.getElementById(inputId(path));
  const target = element?.matches('input, select, textarea')
    ? element
    : element?.parentElement?.querySelector<HTMLElement>('button, input');
  target?.focus();
}

/** Once a notice goes with the button in it that had focus, `target` takes the focus: it is never left on the page. */
export function useFocusAfter(noticeShown: boolean, target: () => HTMLElement | null) {
  const wasShown = useRef(noticeShown);
  useLayoutEffect(() => {
    if (wasShown.current && !noticeShown && document.activeElement === document.body)
      target()?.focus();
    wasShown.current = noticeShown;
  });
}
