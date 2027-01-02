import { useState } from "react";
import { toast } from "sonner";
import { useTranslation } from "react-i18next";
import { ADMIN_ROLE, useRoleId } from "@/api/roles";
import {
  isAdmin,
  isLastAdmin,
  isSelf,
  useGiveUserRole,
  useRevokeUser,
  useTakeUserRole,
  useUsers,
  type User,
} from "@/api/users";

interface UseUserManagementOptions {
  currentCallsign: string | null;
}

export function useUserManagement({
  currentCallsign,
}: UseUserManagementOptions) {
  const { t } = useTranslation();
  const [selectedUser, setSelectedUser] = useState<User | null>(null);
  const [userDialogOpen, setUserDialogOpen] = useState(false);
  const [selectedUsers, setSelectedUsers] = useState<string[]>([]);
  const [bulkMode, setBulkMode] = useState(false);
  const [bulkAction, setBulkAction] = useState<
    "promote" | "demote" | "remove" | null
  >(null);

  // Confirmation states
  const [promoteConfirmOpen, setPromoteConfirmOpen] = useState(false);
  const [demoteConfirmOpen, setDemoteConfirmOpen] = useState(false);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);
  const [bulkConfirmOpen, setBulkConfirmOpen] = useState(false);
  const [bulkLoading, setBulkLoading] = useState(false);

  const { data: users, isLoading, refetch } = useUsers("active", 10000);

  // Promotion and demotion give and take one role: admin.
  const adminRole = useRoleId(ADMIN_ROLE);

  const promoteUserMutation = useGiveUserRole({
    onSuccess: () => {
      toast.success(
        t("manageUsers.messages.promoted", {
          callsign: selectedUser?.callsign,
        }),
      );
      setPromoteConfirmOpen(false);
      setUserDialogOpen(false);
      refetch();
    },
    onError: (error) => {
      toast.error(
        t("manageUsers.messages.promoteFailed", { error: error.message }),
      );
    },
  });

  const demoteUserMutation = useTakeUserRole({
    onSuccess: () => {
      toast.success(
        t("manageUsers.messages.demoted", { callsign: selectedUser?.callsign }),
      );
      setDemoteConfirmOpen(false);
      setUserDialogOpen(false);
      refetch();
    },
    onError: (error) => {
      toast.error(
        t("manageUsers.messages.demoteFailed", { error: error.message }),
      );
    },
  });

  const deleteUserMutation = useRevokeUser({
    onSuccess: () => {
      toast.error(
        t("manageUsers.messages.removed", { callsign: selectedUser?.callsign }),
      );
      setDeleteConfirmOpen(false);
      setUserDialogOpen(false);
      refetch();
    },
    onError: (error) => {
      toast.error(
        t("manageUsers.messages.removeFailed", { error: error.message }),
      );
    },
  });

  // For bulk: the mutations above toast for each user
  const bulkPromote = useGiveUserRole();
  const bulkDemote = useTakeUserRole();
  const bulkRemove = useRevokeUser();

  const admins = users?.filter(isAdmin) || [];
  const nonAdmins = users?.filter((user) => !isAdmin(user)) || [];

  const live = users?.find((user) => user.id === selectedUser?.id);
  const shownUser = userDialogOpen ? (live ?? selectedUser) : selectedUser;

  const isCurrentUser = (user: User) => isSelf(user, currentCallsign);

  const hasAdminSelected = admins.some((admin) =>
    selectedUsers.includes(admin.id),
  );

  const toggleUserSelection = (user: User) => {
    if (isCurrentUser(user)) {
      toast.error(t("manageUsers.messages.cannotSelectSelf"));
      return;
    }
    setSelectedUsers((prev) =>
      prev.includes(user.id)
        ? prev.filter((id) => id !== user.id)
        : [...prev, user.id],
    );
  };

  const handlePromoteClick = () => {
    if (!selectedUser) return;
    setPromoteConfirmOpen(true);
  };

  const handlePromoteConfirm = () => {
    if (!selectedUser) return;
    promoteUserMutation.mutate({ userId: selectedUser.id, roleId: adminRole });
  };

  const handleDemoteClick = () => {
    if (!selectedUser) return;
    if (isCurrentUser(selectedUser)) {
      toast.error(t("manageUsers.messages.cannotDemoteOwn"));
      return;
    }
    setDemoteConfirmOpen(true);
  };

  const handleDemoteConfirm = () => {
    if (!selectedUser) return;
    demoteUserMutation.mutate({ userId: selectedUser.id, roleId: adminRole });
  };

  const handleRemoveClick = () => {
    if (!selectedUser) return;

    if (isCurrentUser(selectedUser)) {
      toast.error(t("manageUsers.messages.cannotDeleteOwn"));
      return;
    }

    if (isLastAdmin(admins, selectedUser)) {
      toast.error(t("manageUsers.messages.cannotDeleteLastAdmin"));
      return;
    }

    setDeleteConfirmOpen(true);
  };

  const handleRemoveConfirm = () => {
    if (!selectedUser) return;
    deleteUserMutation.mutate(selectedUser.id);
  };

  const handleBulkPromote = () => {
    setBulkAction("promote");
    setBulkConfirmOpen(true);
  };

  const handleBulkDemote = () => {
    setBulkAction("demote");
    setBulkConfirmOpen(true);
  };

  const handleBulkRemove = () => {
    setBulkAction("remove");
    setBulkConfirmOpen(true);
  };

  const confirmBulkAction = async () => {
    if (!bulkAction || bulkLoading) return;
    setBulkLoading(true);
    try {
      for (const userId of selectedUsers) {
        if (bulkAction === "promote") {
          await bulkPromote.mutateAsync({ userId, roleId: adminRole });
        } else if (bulkAction === "demote") {
          await bulkDemote.mutateAsync({ userId, roleId: adminRole });
        } else {
          await bulkRemove.mutateAsync(userId);
        }
      }
      toast.success(
        t("manageUsers.messages.bulkSuccess", { count: selectedUsers.length }),
      );
      setBulkMode(false);
    } catch (error) {
      toast.error(
        t(`manageUsers.messages.${bulkAction}Failed`, {
          error: (error as Error).message,
        }),
      );
    } finally {
      setSelectedUsers([]);
      setBulkLoading(false);
      setBulkConfirmOpen(false);
      refetch();
    }
  };

  const changeUserDialogOpen = (open: boolean) => {
    setSelectedUser(shownUser); // Shown while the dialog fades out
    setUserDialogOpen(open);
  };

  const openUser = (user: User) => {
    setSelectedUser(user);
    setUserDialogOpen(true);
  };

  const toggleBulkMode = () => {
    setBulkMode(!bulkMode);
    setSelectedUsers([]);
  };

  return {
    // Data
    users,
    admins,
    nonAdmins,
    isLoading,

    // Selection state
    selectedUser: shownUser,
    openUser,
    refetch,
    userDialogOpen,
    setUserDialogOpen: changeUserDialogOpen,
    selectedUsers,
    bulkMode,
    bulkAction,
    hasAdminSelected,

    // Confirmation states
    promoteConfirmOpen,
    setPromoteConfirmOpen,
    demoteConfirmOpen,
    setDemoteConfirmOpen,
    deleteConfirmOpen,
    setDeleteConfirmOpen,
    bulkConfirmOpen,
    setBulkConfirmOpen,
    bulkLoading,

    // Mutations
    promoteUserMutation,
    demoteUserMutation,
    deleteUserMutation,

    // Helpers
    isAdmin,
    isCurrentUser,

    // Actions
    toggleUserSelection,
    toggleBulkMode,
    handlePromoteClick,
    handlePromoteConfirm,
    handleDemoteClick,
    handleDemoteConfirm,
    handleRemoveClick,
    handleRemoveConfirm,
    handleBulkPromote,
    handleBulkDemote,
    handleBulkRemove,
    confirmBulkAction,
  };
}
