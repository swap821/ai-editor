import { createContext, useContext } from 'react';

/** The places of the resting face's menu, in the order they are read (RestMenu). */
export const REST_SLOTS = ['view', 'talk', 'account', 'stop', 'connection'] as const;
export type RestSlotName = typeof REST_SLOTS[number];
export type RestSlots = Record<RestSlotName, HTMLElement>;

/** The menu's places while it stands, or null: working, a phone, a short screen. */
export const RestSlotsContext = createContext<RestSlots | null>(null);

/** Whether the controls live in the resting face's menu now. */
export function useInRestMenu(): boolean {
  return useContext(RestSlotsContext) !== null;
}
