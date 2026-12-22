import { useSyncExternalStore } from "react";

const neverChanges = () => () => {};

/** Minutes UTC is ahead of this browser's clock (-300 in Karachi); null until the browser has said (the server can't know). */
export const useUtcOffset = () => useSyncExternalStore(neverChanges, () => new Date().getTimezoneOffset(), () => null);
