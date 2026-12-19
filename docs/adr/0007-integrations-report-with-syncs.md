# Integrations report with Syncs

Core does not know how an Integration works, and an Integration can be slow or down. Core thus never calls an Integration. The controller of an Integration reads the Users, Groups, and Roles. It writes and owns the UserSync, GroupSync, and RoleSync resources. Core reads these Syncs to know which resources the Integration handled and if there were errors.

An Integration chooses the resources that it handles. A resource without a Sync is not an error.
