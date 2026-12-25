import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "../services/api";

export function useApi<T>(path: string | null, refetchInterval?: (data: T | undefined) => number | false, keepOld = false) {
  return useQuery<T>({
    queryKey: [path],
    queryFn: () => api<T>(path!),
    enabled: path !== null,
    placeholderData: keepOld ? keepPreviousData : undefined, // no flash of an empty page while a filter loads
    refetchInterval: refetchInterval ? (q) => refetchInterval(q.state.data) : false,
  });
}
