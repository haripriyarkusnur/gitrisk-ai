import { useQuery } from "@tanstack/react-query";
import { api } from "../services/api";

export function useApi<T>(path: string | null, refetchInterval?: (data: T | undefined) => number | false) {
  return useQuery<T>({
    queryKey: [path],
    queryFn: () => api<T>(path!),
    enabled: path !== null,
    refetchInterval: refetchInterval ? (q) => refetchInterval(q.state.data) : false,
  });
}
