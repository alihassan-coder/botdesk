import { app, Menu, type MenuItemConstructorOptions } from "electron";

/**
 * The app's menu. On Windows and Linux it hides until Alt is pressed; macOS always shows its menu
 * bar. Editing shortcuts (copy, paste, undo) only work in Electron when a menu has them.
 */
export function setAppMenu({ quit, checkForUpdates }: { quit(): void; checkForUpdates(): void }): void {
  const mac = process.platform === "darwin";
  const updatesItem: MenuItemConstructorOptions = { label: "Check for updates…", click: checkForUpdates };
  const fileMenu: MenuItemConstructorOptions[] = mac
    ? []
    : [updatesItem, { type: "separator" }, { label: "Quit BotDesk", accelerator: "Ctrl+Q", click: quit }];
  const template: MenuItemConstructorOptions[] = [
    ...(mac
      ? [
          {
            label: "BotDesk",
            submenu: [
              { role: "about" },
              updatesItem,
              { type: "separator" },
              { role: "hide" },
              { role: "hideOthers" },
              { role: "unhide" },
              { type: "separator" },
              { label: "Quit BotDesk", accelerator: "Cmd+Q", click: quit },
            ],
          } satisfies MenuItemConstructorOptions,
        ]
      : [{ label: "File", submenu: fileMenu } satisfies MenuItemConstructorOptions]),
    { role: "editMenu" },
    {
      label: "View",
      submenu: [
        { role: "reload" },
        { role: "forceReload" },
        // Developer tools only while developing: in an installed app they would let anyone script the page.
        ...(app.isPackaged ? [] : [{ role: "toggleDevTools" } satisfies MenuItemConstructorOptions]),
        { type: "separator" },
        { role: "resetZoom" },
        { role: "zoomIn" },
        { role: "zoomOut" },
        { type: "separator" },
        { role: "togglefullscreen" },
      ],
    },
    { role: "windowMenu" },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}
