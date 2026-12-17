import { supabase } from "./supabase"

export type RoleName = "admin" | "user"

export type Role = {
  role_id: string
  role_name: RoleName
}

export type UserProfile = {
  user_id: string
  username: string | null
  full_name: string | null
  email: string
  created_at: string
  updated_at: string
}

export type UserWithRoles = UserProfile & {
  roles: RoleName[]
}

type EmbeddedRole = { role_name: RoleName } | { role_name: RoleName }[] | null

function roleNameOf(embedded: EmbeddedRole): RoleName | null {
  if (!embedded) return null
  const role = Array.isArray(embedded) ? embedded[0] : embedded
  return role?.role_name ?? null
}

export async function getCurrentUserRoles(): Promise<RoleName[]> {
  const { data: authData } = await supabase.auth.getUser()
  const userId = authData.user?.id
  if (!userId) return []

  const { data, error } = await supabase
    .from("user_roles")
    .select("roles(role_name)")
    .eq("user_id", userId)
  if (error) throw error

  return ((data ?? []) as unknown as Array<{ roles: EmbeddedRole }>)
    .map((row) => roleNameOf(row.roles))
    .filter((name): name is RoleName => Boolean(name))
}

export async function listUsersWithRoles(): Promise<UserWithRoles[]> {
  const { data, error } = await supabase
    .from("users")
    .select("*, user_roles(roles(role_name))")
    .order("created_at", { ascending: true })
  if (error) throw error

  return (
    (data ?? []) as unknown as Array<
      UserProfile & { user_roles: Array<{ roles: EmbeddedRole }> }
    >
  ).map((row) => {
    const { user_roles, ...profile } = row
    const roles = (user_roles ?? [])
      .map((entry) => roleNameOf(entry.roles))
      .filter((name): name is RoleName => Boolean(name))
    return { ...profile, roles }
  })
}

export async function setUserRole(userId: string, roleName: RoleName, enabled: boolean) {
  const { data: role, error: roleError } = await supabase
    .from("roles")
    .select("role_id")
    .eq("role_name", roleName)
    .single()
  if (roleError) throw roleError

  const roleId = (role as Pick<Role, "role_id">).role_id

  if (enabled) {
    const { error } = await supabase
      .from("user_roles")
      .insert({ user_id: userId, role_id: roleId })
    if (error && error.code !== "23505") throw error
  } else {
    const { error } = await supabase
      .from("user_roles")
      .delete()
      .eq("user_id", userId)
      .eq("role_id", roleId)
    if (error) throw error
  }
}
