/**
 * Run a dropdown / context menu item's action after the menu has closed.
 *
 * Radix menus are modal: while open they set `pointer-events: none` on
 * <body>, and restore it as they unmount. A Dialog / AlertDialog / Sheet /
 * confirm opened synchronously from the item's handler mounts while the menu
 * is still unmounting, captures that `none` as the value to restore, and puts
 * it back when it closes, so the whole page stops taking clicks.
 *
 *     <DropdownMenuItem onClick={() => afterMenuClose(() => setEditOpen(true))}>
 *
 * Use it for every item that opens a dialog, sheet or confirm (navigation and
 * in-place edits don't need it). `RowActionsMenu` already defers its actions;
 * `menu-dialog-deferral.test.ts` checks the other menus.
 */
export function afterMenuClose(action: () => void): void {
    setTimeout(action, 0);
}
