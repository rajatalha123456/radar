"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus } from "lucide-react";
import { useState } from "react";

import { DataTable } from "@/components/data-table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { ErrorText, Loading, PageHeader } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/input";
import { api, type Page, type User } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { can, ROLES, roleLabel } from "@/lib/permissions";
import { formatDateTime } from "@/lib/utils";

function RolePicker({ value, onChange }: { value: string[]; onChange: (roles: string[]) => void }) {
  return (
    <div className="grid grid-cols-2 gap-2">
      {ROLES.map((r) => (
        <label key={r.value} className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={value.includes(r.value)}
            onChange={(e) =>
              onChange(e.target.checked ? [...value, r.value] : value.filter((v) => v !== r.value))
            }
          />
          {r.label}
        </label>
      ))}
    </div>
  );
}

function UserForm({ user, onDone }: { user?: User; onDone: () => void }) {
  const qc = useQueryClient();
  const [email, setEmail] = useState(user?.email ?? "");
  const [name, setName] = useState(user?.name ?? "");
  const [password, setPassword] = useState("");
  const [roles, setRoles] = useState<string[]>(user?.roles ?? []);
  const [active, setActive] = useState(user?.is_active ?? true);
  const save = useMutation({
    mutationFn: () =>
      user
        ? api<User>(`/users/${user.id}`, {
            method: "PATCH",
            body: { name, roles, is_active: active, ...(password ? { password } : {}) },
          })
        : api<User>("/users", { method: "POST", body: { email, name, password, roles } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["users"] });
      onDone();
    },
  });
  return (
    <form
      className="grid gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      {!user ? (
        <Field label="Email">
          <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
      ) : null}
      <Field label="Name">
        <Input required value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label={user ? "New password (optional)" : "Initial password"} hint="At least 12 characters.">
        <Input
          type="password"
          autoComplete="new-password"
          required={!user}
          minLength={12}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </Field>
      <Field label="Roles">
        <RolePicker value={roles} onChange={setRoles} />
      </Field>
      {user ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active
        </label>
      ) : null}
      <ErrorText error={save.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={save.isPending}>
          {user ? "Save" : "Create user"}
        </Button>
      </div>
    </form>
  );
}

export default function UsersPage() {
  const { data: me } = useMe();
  const [editing, setEditing] = useState<User | "new" | null>(null);
  const users = useQuery({
    queryKey: ["users"],
    queryFn: () => api<Page<User>>("/users", { query: { page_size: 100 } }),
  });
  const canWrite = can(me, "settings", "W");

  const columns: ColumnDef<User, unknown>[] = [
    { accessorKey: "name", header: "Name" },
    { accessorKey: "email", header: "Email" },
    {
      id: "roles",
      accessorFn: (u) => u.roles.join(" "),
      header: "Roles",
      cell: ({ row }) => (
        <div className="flex flex-wrap gap-1">
          {row.original.roles.map((r) => (
            <Badge key={r} variant="secondary">
              {roleLabel(r)}
            </Badge>
          ))}
        </div>
      ),
    },
    {
      accessorKey: "is_active",
      header: "Status",
      cell: ({ row }) => (
        <div className="flex gap-1">
          <Badge variant={row.original.is_active ? "success" : "destructive"}>
            {row.original.is_active ? "active" : "inactive"}
          </Badge>
          {row.original.totp_enabled ? <Badge variant="outline">2FA</Badge> : null}
        </div>
      ),
    },
    { accessorKey: "last_login_at", header: "Last login", cell: ({ getValue }) => formatDateTime(getValue() as string | null) },
  ];

  return (
    <>
      <PageHeader
        title="Users"
        description="People who can use Novu Deal Radar and their roles. A user may hold several roles."
        actions={
          canWrite ? (
            <Button onClick={() => setEditing("new")}>
              <Plus /> New user
            </Button>
          ) : null
        }
      />
      <Card>
        <CardContent className="pt-5">
          {users.isLoading ? (
            <Loading />
          ) : (
            <DataTable
              data={users.data?.items ?? []}
              columns={columns}
              filterPlaceholder="Filter users…"
              onRowClick={canWrite ? (u) => setEditing(u) : undefined}
            />
          )}
          <ErrorText error={users.error} />
        </CardContent>
      </Card>
      <Dialog
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing === "new" ? "New user" : "Edit user"}
      >
        {editing ? (
          <UserForm user={editing === "new" ? undefined : editing} onDone={() => setEditing(null)} />
        ) : null}
      </Dialog>
    </>
  );
}
