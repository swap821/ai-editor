// BrainstemIntake (frontend plan Phase B, poster phase 2 "Rest + first contact"):
// "Brainstem intake at the base. You speak here (voice / typed light)."
//
// At rest on a wide screen the composer leaves the left column and sits at
// the being's intake, under the conus where the cauda rings already are. The
// scene publishes the conus's screen point every frame (funnelAnchorBus, from
// BodyIntakeAnchors); this hook reads it and writes it to the intake as two
// CSS properties, so the placement never re-renders React. The CSS decides
// WHEN the intake follows the body (livingMirror.css: wide, at rest); every
// other layout keeps the column composer, untouched (the wrapper is
// `display: contents` there).
//
// Honest fallbacks: no WebGL, the conus behind the camera or off-screen, or a
// non-finite point -> the intake is not anchored and waits at bottom-centre.
// Product-only (not mirrored to the lab), like GagosChrome.

import { useEffect } from 'react';
import { getFunnelAnchor } from '../superbrain/lib/funnelAnchorBus';

/** Space kept between the intake and the screen's edges, in CSS px. */
export const INTAKE_MARGIN_PX = 16;
/** How far below the conus the intake's top edge sits, as a share of the
 *  viewport's height (the being scales with it): the cauda fans out and its
 *  rings glow just under the conus, so the intake sits beneath them and the
 *  rings stay visible ("you speak here"). Measured at 1440x900: conus 745 px,
 *  rings to ~800 px, intake top 817 px. */
export const INTAKE_GAP_VH = 0.08;

/**
 * Where the intake's centre-top goes for this frame, or not anchored.
 * Pure, so the placement is tested without a scene.
 *
 * @param {{x:number,y:number,visible:boolean}} anchor the conus on screen
 * @param {{width:number,height:number}} viewport the window, CSS px
 * @param {{width:number,height:number}} intake the intake's own size, CSS px
 * @returns {{anchored:false} | {anchored:true,x:number,y:number}}
 */
export function intakePlacement(anchor, viewport, intake) {
  if (!anchor || !anchor.visible) return { anchored: false };
  const { x, y } = anchor;
  if (!Number.isFinite(x) || !Number.isFinite(y)) return { anchored: false };
  if (x < 0 || x > viewport.width || y < 0 || y > viewport.height) return { anchored: false };
  const half = intake.width / 2;
  const minX = INTAKE_MARGIN_PX + half;
  const maxX = viewport.width - INTAKE_MARGIN_PX - half;
  const cx = minX > maxX ? viewport.width / 2 : Math.min(Math.max(x, minX), maxX);
  const lowest = viewport.height - INTAKE_MARGIN_PX - intake.height;
  const top = Math.max(INTAKE_MARGIN_PX, Math.min(y + INTAKE_GAP_VH * viewport.height, lowest));
  return { anchored: true, x: Math.round(cx), y: Math.round(top) };
}

/** The face's own rule for the intake, `.lm-app { }`, in a style element of
 *  its own. Writing the intake there changes no element attribute: the face's
 *  layout observers (the work tether and the work plane watch `.lm-app`'s
 *  `style` attribute) are not woken by the body's sway, frame after frame.
 *  @returns {CSSStyleDeclaration | null} */
export function faceIntakeStyle() {
  if (typeof document === 'undefined') return null;
  let element = document.head.querySelector('style[data-owner="brainstem-intake"]');
  if (!element) {
    element = document.createElement('style');
    element.setAttribute('data-owner', 'brainstem-intake');
    document.head.appendChild(element);
  }
  const sheet = /** @type {HTMLStyleElement} */ (element).sheet;
  if (!sheet) return null;
  if (!sheet.cssRules.length) sheet.insertRule('.lm-app {}', 0);
  return /** @type {CSSStyleRule} */ (sheet.cssRules[0]).style;
}

/**
 * Keep `ref`'s element at the being's intake: each animation frame, write the
 * placement as `--intake-x` / `--intake-y` and `data-intake-anchored`, only
 * when it changed. The browser pauses the frames in a hidden tab.
 *
 * In a face (`.lm-app`) they go to the face's own rule (faceIntakeStyle), so
 * whatever else lives at the intake (the account control, the connection
 * line, Stop) reads the same point; `data-intake-anchored` marks the face.
 * While the face is working nothing reads them, so none are written. A
 * composer outside a face keeps them on itself.
 *
 * @param {{current: HTMLElement | null}} ref
 */
export function useBrainstemIntake(ref) {
  useEffect(() => {
    const element = ref.current;
    if (!element || typeof window === 'undefined' || !window.requestAnimationFrame) return undefined;
    const face = element.closest('.lm-app');
    const marked = face ?? element;
    const style = face ? faceIntakeStyle() ?? element.style : element.style;
    let frame = 0;
    let last = '';
    const clear = () => {
      style.removeProperty('--intake-x');
      style.removeProperty('--intake-y');
      delete marked.dataset.intakeAnchored;
    };
    const place = () => {
      frame = window.requestAnimationFrame(place);
      const placed = face?.getAttribute('data-working') === 'true'
        ? { anchored: false }
        : intakePlacement(
          getFunnelAnchor(),
          { width: window.innerWidth, height: window.innerHeight },
          { width: element.offsetWidth, height: element.offsetHeight },
        );
      const key = placed.anchored ? `${placed.x}|${placed.y}` : 'free';
      if (key === last) return;
      last = key;
      if (placed.anchored) {
        style.setProperty('--intake-x', `${placed.x}px`);
        style.setProperty('--intake-y', `${placed.y}px`);
        marked.dataset.intakeAnchored = 'true';
      } else clear();
    };
    frame = window.requestAnimationFrame(place);
    return () => {
      window.cancelAnimationFrame(frame);
      clear();
    };
  }, [ref]);
}
