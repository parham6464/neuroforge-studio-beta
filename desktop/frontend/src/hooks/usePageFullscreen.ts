import { useCallback, useEffect, useState } from 'react';

/** Toggle a page-level fullscreen overlay and (when allowed) native window fullscreen. */
export function usePageFullscreen() {
  const [fullscreen, setFullscreen] = useState(false);

  const exit = useCallback(() => {
    setFullscreen(false);
    if (typeof document !== 'undefined' && document.fullscreenElement) {
      void document.exitFullscreen?.().catch(() => undefined);
    }
  }, []);

  const toggle = useCallback(() => {
    setFullscreen((current) => {
      const next = !current;
      try {
        if (next) {
          if (document.documentElement.requestFullscreen && !document.fullscreenElement) {
            void document.documentElement.requestFullscreen().catch(() => undefined);
          }
        } else if (document.fullscreenElement) {
          void document.exitFullscreen().catch(() => undefined);
        }
      } catch {
        /* CSS overlay still fills the window when native fullscreen is blocked */
      }
      return next;
    });
  }, []);

  useEffect(() => {
    const onFullscreenChange = () => {
      if (!document.fullscreenElement) setFullscreen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && fullscreen) exit();
    };
    document.addEventListener('fullscreenchange', onFullscreenChange);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('fullscreenchange', onFullscreenChange);
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [fullscreen, exit]);

  return { fullscreen, toggle, exit };
}
