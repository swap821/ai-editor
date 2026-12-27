import { Points } from 'three';

/**
 * No cloud of points is ever what lies under the mouse.
 *
 * Asked what lies there, three.js answers with every single point near the mouse,
 * and the event system of the scene compares each answer with each. The being is up
 * to 256,000 points: one move of the mouse stood the page still for 61 seconds
 * (2026-12-27). What is meant to be pressed in the scene is a mesh of its own.
 */
Points.prototype.raycast = () => undefined;
