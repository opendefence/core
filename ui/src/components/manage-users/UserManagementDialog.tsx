"use client";

import { useState } from "react";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useTranslation } from "react-i18next";
import {
  useGiveUserRole,
  useTakeUserRole,
  useUserGroups,
  type User,
} from "@/api/users";
import {
  granting,
  useAddGroupMember,
  useGroups,
  useRemoveGroupMember,
} from "@/api/groups";
import {
  CertificateCount,
  CertificateList,
} from "@/components/certificates/CertificateList";
import { RemovableList } from "@/components/manage-groups/RemovableList";
import { GroupPicker } from "@/components/pickers/GroupPicker";
import { RolePicker } from "@/components/pickers/RolePicker";

interface UserManagementDialogProps {
  user: User | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  isAdmin: boolean;
  isCurrentUser: boolean;
  adminsCount: number;
  isLoading: boolean;
  onPromote: () => void;
  onDemote: () => void;
  onRemove: () => void;
  /** Reload the list, so an edit here shows in the rows behind. */
  onChanged: () => void;
}

export function UserManagementDialog({
  user,
  open,
  onOpenChange,
  isAdmin,
  isCurrentUser,
  adminsCount,
  isLoading,
  onPromote,
  onDemote,
  onRemove,
  onChanged,
}: UserManagementDialogProps) {
  const { t } = useTranslation();
  const [view, setView] = useState<string | null>(null);
  const [rolePickerOpen, setRolePickerOpen] = useState(false);
  const [groupPickerOpen, setGroupPickerOpen] = useState(false);

  const { data: groups } = useGroups();
  const { data: userGroups, refetch: refetchGroups } = useUserGroups(user?.id);

  const changed = () => {
    setRolePickerOpen(false);
    setGroupPickerOpen(false);
    refetchGroups();
    onChanged();
  };
  const failed = (error: Error) => toast.error(error.message);
  const options = { onSuccess: changed, onError: failed };

  const giveRole = useGiveUserRole(options);
  const takeRole = useTakeUserRole(options);
  const addGroup = useAddGroupMember(options);
  const removeGroup = useRemoveGroupMember(options);

  const isChanging =
    giveRole.isPending ||
    takeRole.isPending ||
    addGroup.isPending ||
    removeGroup.isPending;

  const canRemove = !isCurrentUser && !(isAdmin && adminsCount <= 1);
  const canDemote = !isCurrentUser;

  const directRoles = user?.roles ?? [];
  const direct = new Set(directRoles.map((role) => role.id));
  const roleEntries = [
    ...directRoles.map((role) => ({ id: role.id, label: role.displayName })),
    ...(user?.effectiveRoles ?? [])
      .filter((role) => !direct.has(role.id))
      .map((role) => ({
        id: role.id,
        label: role.displayName,
        note: t("manageUsers.userDialog.fromGroup", {
          group: granting(groups, role.id)
            .map((group) => group.displayName)
            .join(", "),
        }),
        fixed: true,
      })),
  ];
  const groupEntries = (userGroups ?? []).map((group) => ({
    id: group.id,
    label: group.displayName,
  }));

  const labels = (entries: { label: string }[]) =>
    entries.map((entry) => entry.label).join(", ");

  const sections = [
    {
      id: "certificates",
      title: t("certificates.title"),
      summary: user && <CertificateCount userId={user.id} />,
      content: user && <CertificateList userId={user.id} />,
    },
    {
      id: "roles",
      title: t("manageUsers.userDialog.roles"),
      summary: labels(roleEntries) || t("manageUsers.userDialog.noRoles"),
      content: (
        <>
          <RemovableList
            entries={roleEntries}
            empty={t("manageUsers.userDialog.noRoles")}
            removeLabel={t("manageUsers.userDialog.removeRole")}
            onRemove={(roleId) =>
              user && takeRole.mutate({ userId: user.id, roleId })
            }
            disabled={isChanging || isLoading}
            testid="user-roles"
          />
          <Button
            variant="outline"
            onClick={() => setRolePickerOpen(true)}
            disabled={isChanging || isLoading}
            className="w-full"
            data-testid="user-add-role"
          >
            <Plus className="w-4 h-4 mr-2" />
            {t("manageUsers.userDialog.addRole")}
          </Button>
        </>
      ),
    },
    {
      id: "groups",
      title: t("manageUsers.userDialog.groups"),
      summary: labels(groupEntries) || t("manageUsers.userDialog.noGroups"),
      content: (
        <>
          <RemovableList
            entries={groupEntries}
            empty={t("manageUsers.userDialog.noGroups")}
            removeLabel={t("manageUsers.userDialog.removeGroup")}
            onRemove={(groupId) =>
              user && removeGroup.mutate({ userId: user.id, groupId })
            }
            disabled={isChanging || isLoading}
            testid="user-groups"
          />
          <Button
            variant="outline"
            onClick={() => setGroupPickerOpen(true)}
            disabled={isChanging || isLoading}
            className="w-full"
            data-testid="user-add-group"
          >
            <Plus className="w-4 h-4 mr-2" />
            {t("manageUsers.userDialog.addGroup")}
          </Button>
        </>
      ),
    },
  ];
  const section = sections.find(({ id }) => id === view);
  const title = user && `${user.callsign} (${user.name})`;

  return (
    <>
      <Dialog
        open={open && !rolePickerOpen && !groupPickerOpen}
        onOpenChange={onOpenChange}
      >
        <DialogContent
          // After the closing animation. A picker also hides this dialog
          onCloseAutoFocus={() => !open && setView(null)}
          data-testid="user-management-dialog"
          data-user-callsign={user?.callsign ?? ""}
          data-user-is-admin={isAdmin ? "true" : "false"}
          data-user-is-current={isCurrentUser ? "true" : "false"}
          className="sm:max-w-md"
        >
          <DialogHeader className="text-left">
            <DialogTitle className="flex items-center gap-2">
              {section && (
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => setView(null)}
                  aria-label={t("manageUsers.userDialog.goBack")}
                  data-testid="user-management-dialog-back-button"
                >
                  <ChevronLeft />
                </Button>
              )}
              {section?.title ?? title}
              {!section && user && (
                <Badge variant="outline" data-testid="user-dialog-state">
                  {t(`manageUsers.states.${user.state}`)}
                </Badge>
              )}
            </DialogTitle>
            <DialogDescription className={section ? "" : "sr-only"}>
              {title}
            </DialogDescription>
          </DialogHeader>
          {section ? (
            <div className="space-y-2">{section.content}</div>
          ) : (
            <div className="divide-y rounded-lg border">
              {sections.map(({ id, title, summary }) => (
                <button
                  key={id}
                  onClick={() => setView(id)}
                  className="flex w-full items-center justify-between gap-2 p-3 text-left text-sm hover:bg-accent/50"
                  data-testid={`user-section-${id}`}
                >
                  <span>
                    <span className="block font-semibold">{title}</span>
                    <span className="text-muted-foreground">{summary}</span>
                  </span>
                  <ChevronRight className="w-4 h-4 shrink-0" />
                </button>
              ))}
            </div>
          )}
          {!section && (
            <DialogFooter className="flex-row gap-2 sm:justify-between pt-4 border-t">
              <Button
                data-testid="user-management-dialog-remove-button"
                variant="outline"
                onClick={onRemove}
                className="flex-1 bg-transparent"
                disabled={isLoading || !canRemove}
                title={
                  isCurrentUser
                    ? t("manageUsers.tooltips.cannotRemove")
                    : undefined
                }
              >
                {t("manageUsers.userDialog.remove")}
              </Button>

              {!isAdmin ? (
                <Button
                  data-testid="user-management-dialog-promote-button"
                  variant={"outline"}
                  onClick={onPromote}
                  className="flex-1 bg-primary-light hover:bg-primary-light/90"
                  disabled={isLoading}
                >
                  {t("manageUsers.userDialog.promote")}
                </Button>
              ) : (
                <Button
                  data-testid="user-management-dialog-demote-button"
                  onClick={onDemote}
                  variant={"outline"}
                  className="flex-1 bg-primary-light hover:bg-primary-light/90"
                  disabled={isLoading || !canDemote}
                  title={
                    isCurrentUser
                      ? t("manageUsers.tooltips.cannotDemote")
                      : undefined
                  }
                >
                  {t("manageUsers.userDialog.demote")}
                </Button>
              )}
            </DialogFooter>
          )}
        </DialogContent>
      </Dialog>

      <RolePicker
        open={rolePickerOpen}
        onOpenChange={setRolePickerOpen}
        title={t("manageUsers.userDialog.addRole")}
        description={t("manageUsers.userDialog.addRoleDescription", {
          callsign: user?.callsign,
        })}
        exclude={directRoles.map((role) => role.id)}
        onPick={(roleId) =>
          user && giveRole.mutate({ userId: user.id, roleId })
        }
      />

      <GroupPicker
        open={groupPickerOpen}
        onOpenChange={setGroupPickerOpen}
        title={t("manageUsers.userDialog.addGroup")}
        description={t("manageUsers.userDialog.addGroupDescription", {
          callsign: user?.callsign,
        })}
        exclude={groupEntries.map((group) => group.id)}
        onPick={(groupId) =>
          user && groupId && addGroup.mutate({ groupId, userId: user.id })
        }
      />
    </>
  );
}
