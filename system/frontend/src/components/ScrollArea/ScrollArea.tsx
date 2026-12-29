/**
 * Scrolls its content with the thin bar of the app in place of the one of the browser.
 *
 * The scrolling itself stays native, so wheel, touch and keyboard work as usual. The bar floats
 * over the content, shows up while scrolling or under the pointer, and can be dragged.
 */
import { useEffect, useRef, type PointerEvent, type ReactNode } from 'react';

/** Height under which the thumb would be hard to grab, in pixels. */
const shortestThumb = 36;
/** Time the bar stays in sight after the last movement, in milliseconds. */
const visibleMs = 900;

/** Props of {@link ScrollArea}. */
export interface ScrollAreaProps {
  /** Class of the box around the content. */
  readonly className: string;
  readonly children: ReactNode;
}

/**
 * Fills the space it is given and scrolls the content that does not fit.
 *
 * @param props - The content and the class of the box around it.
 */
export function ScrollArea({ className, children }: ScrollAreaProps) {
  const view = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const track = useRef<HTMLDivElement>(null);
  const thumb = useRef<HTMLDivElement>(null);
  /** Where the thumb was grabbed and how far the content was scrolled, while dragging. */
  const grip = useRef<{ readonly y: number; readonly top: number } | null>(null);

  useEffect(() => {
    const [box, inner, rail, bar] = [view.current, content.current, track.current, thumb.current];
    if (box === null || inner === null || rail === null || bar === null) {
      return;
    }
    let timer = 0;
    const place = () => {
      const overflow = box.scrollHeight - box.clientHeight;
      // Heights are rounded, so one pixel may be left over even when everything fits.
      rail.hidden = overflow <= 1;
      if (rail.hidden) {
        return;
      }
      const share = box.clientHeight / box.scrollHeight;
      const height = Math.max(shortestThumb, rail.clientHeight * share);
      const top = (box.scrollTop / overflow) * (rail.clientHeight - height);
      bar.style.height = `${height}px`;
      bar.style.transform = `translateY(${top}px)`;
    };
    const handleScroll = () => {
      place();
      rail.dataset.active = '';
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        delete rail.dataset.active;
      }, visibleMs);
    };
    const observer = new ResizeObserver(place);
    observer.observe(box);
    observer.observe(inner);
    box.addEventListener('scroll', handleScroll, { passive: true });
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
      box.removeEventListener('scroll', handleScroll);
    };
  }, []);

  const drag = (event: PointerEvent<HTMLDivElement>) => {
    const [box, rail] = [view.current, track.current];
    if (grip.current === null || box === null || rail === null) {
      return;
    }
    const room = rail.clientHeight - event.currentTarget.offsetHeight;
    if (room <= 0) {
      return;
    }
    const moved = (event.clientY - grip.current.y) / room;
    box.scrollTop = grip.current.top + moved * (box.scrollHeight - box.clientHeight);
  };

  return (
    <div className="scroll">
      <div ref={view} className="scroll-view">
        <div ref={content} className={className}>
          {children}
        </div>
      </div>
      <div ref={track} className="scroll-track" aria-hidden="true" hidden>
        <div
          ref={thumb}
          className="scroll-thumb"
          onPointerDown={(event) => {
            // Keeps the focus where it is, and does not select the text while dragging.
            event.preventDefault();
            event.currentTarget.setPointerCapture(event.pointerId);
            grip.current = { y: event.clientY, top: view.current?.scrollTop ?? 0 };
          }}
          onPointerMove={drag}
          onLostPointerCapture={() => {
            grip.current = null;
          }}
        />
      </div>
    </div>
  );
}
