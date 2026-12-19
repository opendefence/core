# The name of the User resource is the identity

The name of the User resource (`metadata.name`) identifies a User. The Kubernetes UID does not, because a restore gives each resource a new UID and only the name survives. The user certificate must thus not contain the UID. The callsign is only a display name.

The name has the format `user-XXXX`, where `XXXX` is a random 4-digit number with leading zeros. Examples are `user-4269` and `user-0042`.

A name must not go to a different person later. Thus a User can be deleted only if they were never approved.

The format gives 10 000 names. An approved User keeps their name, so an instance can approve at most 10 000 Users in its life.
