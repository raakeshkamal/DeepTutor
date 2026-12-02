"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * Height of an element that may mount after the first render.
 *
 * The ref is a callback, not a `RefObject`: a screen whose panel only appears
 * once its data has arrived attaches the ref late, and an effect that runs
 * once on mount would have given up on a null `ref.current` and never
 * measured — leaving callers that depend on the height (scroll padding, the
 * review notice's offset above the composer) with a permanent 0.
 */
export function useMeasuredHeight<T extends HTMLElement>() {
  const [element, setElement] = useState<T | null>(null);
  const [height, setHeight] = useState(0);

  const ref = useCallback((node: T | null) => setElement(node), []);

  useEffect(() => {
    if (!element) return;
    const updateHeight = () => setHeight(element.getBoundingClientRect().height);
    updateHeight();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => updateHeight());
    observer.observe(element);
    return () => observer.disconnect();
  }, [element]);

  return { ref, height };
}
