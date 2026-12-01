import { useQuery } from "@tanstack/react-query";
import { api } from "../services/api";
import type { ComponentType } from "../services/types";

export function useCatalog() {
  return useQuery({ queryKey: ["catalog"], queryFn: api.catalog, staleTime: Infinity });
}

export function useTypes(): Record<string, ComponentType> {
  const { data } = useCatalog();
  const out: Record<string, ComponentType> = {};
  for (const c of data?.components ?? []) out[c.type] = c;
  return out;
}

export function useProject(pid?: string) {
  return useQuery({ queryKey: ["project", pid], queryFn: () => api.project(pid!), enabled: !!pid });
}

export function useArchitectures(pid?: string) {
  return useQuery({ queryKey: ["architectures", pid], queryFn: () => api.architectures(pid!), enabled: !!pid });
}

export function useSimulations(pid?: string, poll = false) {
  return useQuery({ queryKey: ["simulations", pid], queryFn: () => api.simulations(pid!), enabled: !!pid, refetchInterval: poll ? 2000 : false });
}

export function useResults(sid?: string | null) {
  return useQuery({ queryKey: ["results", sid], queryFn: () => api.results(sid!), enabled: !!sid, staleTime: Infinity, retry: false });
}
