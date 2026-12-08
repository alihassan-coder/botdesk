import { app, Menu, type MenuItemConstructorOptions } from "electron";

/**
 * The app's menu. On Windows and Linux it hides until Alt is pressed; macOS always shows its menu
 * bar. Editing shortcuts (copy, paste, undo) only work in Electron when a menu has them.
 */
export function setAppMenu({ changeServer, quit }: { changeServer(): void; quit(): void }): void {
  const mac = process.platform === "darwin";
  const fileMenu: MenuItemConstructorOptions[] = [
    { label: "Change server…", click: changeServer },
    { type: "separator" },
    ...(mac ? [] : [{ label: "Quit BotDesk", accelerator: "Ctrl+Q", click: quit } satisfies MenuItemConstructorOptions]),
  ];
  const template: MenuItemConstructorOptions[] = [
    ...(mac
      ? [
          {
            label: "BotDesk",
            submenu: [
              { role: "about" },
              { type: "separator" },
              { label: "Change server…", click: changeServer },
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
