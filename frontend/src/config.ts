export const config = {
  mode:
    import.meta.env.VITE_API_MODE === "http"
      ? ("http" as const)
      : ("mock" as const),
  apiBase: import.meta.env.VITE_API_BASE || "/api/v1",
  devPanel: import.meta.env.DEV && import.meta.env.VITE_DEV_PANEL === "true",
};
