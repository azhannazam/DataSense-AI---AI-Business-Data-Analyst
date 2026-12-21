import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { Health, User } from "../types";

export const useUser = () => useQuery({ queryKey: ["me"], queryFn: () => api.get<User>("/auth/me"), retry: false });
export const useHealth = () =>
  useQuery({ queryKey: ["health"], queryFn: () => api.get<Health>("/health"), refetchInterval: 30_000, retry: false });
