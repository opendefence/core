# The name of the User resource is the identity

The name of the User resource (`metadata.name`) identifies a User. The Kubernetes UID does not, because a restore gives each resource a new UID and only the name survives. The user certificate must thus not contain the UID. The callsign is only a display name.

Each certificate of a User is its own resource. Its name is the User name and an index: the User `matt` has `matt-1` and `matt-2`. The User status lists the serials of all the certificates of that User.

A name must not go to a different person later. Thus a User can be deleted only if they were never approved.

The URI SAN `urn:opendefence:user:<name>` of the user certificate holds the name. The CN `<instance>#<name>` is only a label for the person.
