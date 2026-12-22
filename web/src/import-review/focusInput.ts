import { inputId } from '../recipe-form/formTools';

/** Focus the input a form path names (the recipe form's ids), or the button beside a picked item. */
export function focusInput(path: string) {
  const element = document.getElementById(inputId(path));
  const target = element?.matches('input, select, textarea')
    ? element
    : element?.parentElement?.querySelector<HTMLElement>('button, input');
  target?.focus();
}
