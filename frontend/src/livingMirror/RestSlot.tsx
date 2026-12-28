import { useContext, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { RestSlotsContext, type RestSlotName } from './restSlots';

/**
 * A control that waits in the resting face's menu while there is one, and stays
 * where it is written otherwise. It moves the control, never its state's owner.
 * `when` keeps it outside: what a person has to see now is never put away.
 */
export function RestSlot({ name, label, when = true, children }: {
  name: RestSlotName;
  /** What the row is about; the control beside it shows its present value. */
  label?: string;
  when?: boolean;
  children: ReactNode;
}) {
  const slots = useContext(RestSlotsContext);
  if (!slots || !when) return <>{children}</>;
  return createPortal(label
    ? <div className="lm-rest-menu__row"><span className="lm-rest-menu__label">{label}</span>{children}</div>
    : children, slots[name]);
}
