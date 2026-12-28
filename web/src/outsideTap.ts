import { type MouseEvent, type PointerEvent, useRef } from 'react';

/**
 * A backdrop's handlers that call `close` for a tap outside its dialog: pressed and let go on the
 * backdrop itself. A drag that starts inside and ends outside (selecting text) is a click on the
 * backdrop too, as it holds both ends, so where the press started is remembered.
 */
export function useOutsideTap(close: () => void) {
  const pressedOutside = useRef(false);
  return {
    onPointerDown: (event: PointerEvent<HTMLElement>) => {
      pressedOutside.current = event.target === event.currentTarget;
    },
    onClick: (event: MouseEvent<HTMLElement>) => {
      const outside = pressedOutside.current && event.target === event.currentTarget;
      pressedOutside.current = false;
      if (outside) close();
    },
  };
}
