import { Menu, Tray, nativeImage, type MenuItemConstructorOptions } from "electron";
import { join } from "node:path";

export interface TrayActions {
  open(): void;
  changeServer(): void;
  quit(): void;
  /** Null where the system has no login items Electron can set (Linux). */
  startAtLogin: (() => boolean) | null;
  setStartAtLogin(on: boolean): void;
}

/**
 * The tray icon (the menu bar on macOS). Closing the window keeps BotDesk here, so approval
 * notifications still arrive; Quit ends it.
 */
export function createTray(assets: string, actions: TrayActions): Tray {
  const mac = process.platform === "darwin";
  const image = nativeImage.createFromPath(join(assets, mac ? "trayTemplate.png" : "tray.png"));
  if (mac) image.setTemplateImage(true); // macOS colours it for a light or dark menu bar
  const tray = new Tray(image);
  tray.setToolTip("BotDesk");

  const rebuild = () =>
    tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: "Open BotDesk", click: actions.open },
        { type: "separator" },
        ...(actions.startAtLogin ? [startAtLoginItem(actions.startAtLogin(), actions, rebuild)] : []),
        { label: "Change server…", click: actions.changeServer },
        { type: "separator" },
        { label: "Quit BotDesk", click: actions.quit },
      ]),
    );
  rebuild();

  // Windows and Linux: a click opens the window (the menu is on right-click). macOS shows the menu.
  if (!mac) tray.on("click", actions.open);
  return tray;
}

function startAtLoginItem(checked: boolean, actions: TrayActions, rebuild: () => void): MenuItemConstructorOptions {
  return {
    label: "Start at login",
    type: "checkbox",
    checked,
    click: (item) => {
      actions.setStartAtLogin(item.checked);
      rebuild();
    },
  };
}
