/**
 * The surface's anatomical shape and its header, footer and approval text.
 *
 * Moved verbatim out of MaterializedTab.tsx on 2026-12-01 (frontend plan F3), so
 * that file fits GAGOS's 40,000-character bound. MaterializedTab.tsx re-exports
 * what it exported before, so every importer is unchanged.
 */
import { type SurfaceGripMark, type SurfaceShapeEdge, type SurfaceShapeGrammar } from '@/lib/surfaceShapeGrammar';
import * as THREE from 'three';
import type { MaterializedApprovalSurface, MaterializedTabRecord } from '@/lib/tabStore';
import { REPLY_FILEPATH, getMaterializedTabLabel } from '@/lib/tabStore';

function marksForEdge(grammar: SurfaceShapeGrammar, edge: SurfaceShapeEdge, descending = false): SurfaceGripMark[] {
  const marks = grammar.gripMarks.filter((mark) => mark.edge === edge);
  return marks.sort((a, b) => (descending ? b.u - a.u : a.u - b.u));
}

export function makeAnatomicalSurfaceShape(
  width: number,
  height: number,
  radius: number,
  grammar: SurfaceShapeGrammar,
): THREE.Shape {
  const halfW = width * 0.5;
  const halfH = height * 0.5;
  const r = Math.min(radius, halfW, halfH);
  const topY = halfH;
  const rightX = halfW;
  const bottomY = -halfH;
  const leftX = -halfW;
  const topMarks = marksForEdge(grammar, 'top', true);
  const rightMarks = marksForEdge(grammar, 'right');
  const bottomMarks = marksForEdge(grammar, 'bottom');
  const leftMarks = marksForEdge(grammar, 'left', true);
  const scar = grammar.contour.scarDisruption;
  const shape = new THREE.Shape();

  shape.moveTo(leftX + r, bottomY + grammar.tension.cornerLift);

  if (bottomMarks.length === 0) {
    shape.quadraticCurveTo(0, bottomY + grammar.tension.bottomCurve - scar * 0.4, rightX - r, bottomY + grammar.tension.cornerLift * 0.6);
  } else {
    bottomMarks.forEach((mark) => {
      const x = leftX + width * mark.u;
      shape.lineTo(x - mark.radiusScene, bottomY);
      shape.quadraticCurveTo(x, bottomY + mark.indentScene, x + mark.radiusScene, bottomY);
    });
    shape.lineTo(rightX - r, bottomY + grammar.tension.cornerLift * 0.6);
  }

  shape.quadraticCurveTo(rightX + grammar.contour.freeBulge * 0.3, bottomY, rightX, bottomY + r);

  if (rightMarks.length === 0) {
    const sideBulge = grammar.attachment.edges.includes('right') ? -grammar.contour.attachmentPinch : grammar.contour.freeBulge;
    shape.quadraticCurveTo(rightX + sideBulge, 0, rightX, topY - r);
  } else {
    rightMarks.forEach((mark) => {
      const y = bottomY + height * mark.u;
      shape.lineTo(rightX, y - mark.radiusScene);
      shape.quadraticCurveTo(rightX - mark.indentScene, y, rightX, y + mark.radiusScene);
    });
    shape.lineTo(rightX, topY - r);
  }

  shape.quadraticCurveTo(rightX, topY, rightX - r, topY + grammar.tension.cornerLift * 0.4);

  if (topMarks.length === 0) {
    shape.quadraticCurveTo(0, topY + grammar.tension.topCurve + scar * 0.35, leftX + r, topY + grammar.tension.cornerLift * 0.4);
  } else {
    topMarks.forEach((mark) => {
      const x = leftX + width * mark.u;
      shape.lineTo(x + mark.radiusScene, topY);
      shape.quadraticCurveTo(x, topY - mark.indentScene, x - mark.radiusScene, topY);
    });
    shape.lineTo(leftX + r, topY + grammar.tension.cornerLift * 0.4);
  }

  shape.quadraticCurveTo(leftX, topY, leftX, topY - r);

  if (leftMarks.length === 0) {
    const sideBulge = grammar.attachment.edges.includes('left') ? grammar.contour.attachmentPinch : -grammar.contour.freeBulge;
    shape.quadraticCurveTo(leftX + sideBulge, 0, leftX, bottomY + r);
  } else {
    leftMarks.forEach((mark) => {
      const y = bottomY + height * mark.u;
      shape.lineTo(leftX, y + mark.radiusScene);
      shape.quadraticCurveTo(leftX + mark.indentScene, y, leftX, y - mark.radiusScene);
    });
    shape.lineTo(leftX, bottomY + r);
  }

  shape.quadraticCurveTo(leftX, bottomY, leftX + r, bottomY + grammar.tension.cornerLift);
  return shape;
}

function baseName(path: string): string {
  return String(path).split(/[\\/]/).pop() || path;
}

function toUiLabel(value: string): string {
  return String(value || 'other')
    .replace(/[_-]/g, ' ')
    .trim()
    .toUpperCase();
}

export function getSurfaceHeader(tab: MaterializedTabRecord): string {
  if (tab.kind === 'content') {
    if (tab.content?.filepath === REPLY_FILEPATH) return 'GAGOS';
    return tab.content?.filepath.trim() ? baseName(tab.content.filepath) : getMaterializedTabLabel(tab);
  }
  if (tab.kind === 'input') {
    return 'brainstem intake';
  }
  const approval = tab.approval;
  if (!approval) return 'approval required';
  return approval.filepath ? baseName(approval.filepath) : approval.command ? 'command approval' : 'approval required';
}

export function getSurfaceFooter(tab: MaterializedTabRecord): string {
  if (tab.kind === 'content') {
    if (tab.content?.completion === 'incomplete') return 'incomplete';
    if (tab.content?.completion === 'cancelled') return 'cancelled locally';
    if (tab.content?.completion === 'awaiting-approval') return 'waiting for permission';
    if (tab.content?.completion === 'awaiting-replay') return 'waiting for replay response';
    if (tab.content?.completion === 'declined') return 'declined locally';
    if (tab.content?.filepath === REPLY_FILEPATH) return '';
    return tab.content?.language ?? 'text';
  }
  if (tab.kind === 'input') return 'press enter to send';
  if (!tab.approval) return 'human review';
  return `${toUiLabel(tab.approval.kindLabel)} · pending review`;
}

export function getApprovalBody(approval: MaterializedApprovalSurface | null): string {
  if (!approval) return '';
  return String(approval.diff || approval.content || approval.command || approval.explanation || approval.summary || '');
}
