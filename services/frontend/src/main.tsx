import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import App from "@/App";
import { useThemeStore } from "@/store/theme";
import "@/index.css";

// Apply persisted theme before first render so we don't flash light → dark.
useThemeStore.getState().apply();

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Hot lane events fire every few seconds; 5s stale is short enough to
      // feel live without burning a request per heartbeat. WS invalidations
      // bypass staleTime anyway.
      staleTime: 5_000,
      refetchOnWindowFocus: false,
    },
  },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </React.StrictMode>,
);
