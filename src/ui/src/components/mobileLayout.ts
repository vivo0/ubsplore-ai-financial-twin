import { useSyncExternalStore } from "react";

const mobile = window.matchMedia("(max-width: 800px), (max-height: 540px) and (pointer: coarse)");
function subscribe(listener: () => void) {
  mobile.addEventListener("change", listener);
  return () => mobile.removeEventListener("change", listener);
}
export function useMobileLayout() {
  return useSyncExternalStore(subscribe, () => mobile.matches);
}
