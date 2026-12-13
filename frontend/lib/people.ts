import { useQuery } from "@tanstack/react-query";

import type { Person } from "@/lib/accounts";
import { api } from "@/lib/api";

/** Active colleagues for owner and assignee pickers (GET /users/directory). */
export function usePeople() {
  return useQuery({ queryKey: ["people"], queryFn: () => api<Person[]>("/users/directory"), staleTime: 60_000 });
}
