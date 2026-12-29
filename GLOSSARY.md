# OpenDefence core

The language of OpenDefence core: the users, groups, roles, and integrations of an OpenDefence platform.

## Language

### Platform

**Platform**:
The running system that integrations are installed on. It is base and core at minimum. Integrations are not part of it.

**Base**:
The part of the platform below core. It supplies the cluster services that core uses: certificate authorities, ingress, the service mesh, and the generation of secrets.

**Core**:
The part of the platform that owns the platform resources. The software, the namespace, and the data of an Integration are outside core.

**Instance**:
One installed platform. Its public domain identifies it.
_Avoid_: Deployment, environment, cluster

**Operator**:
The person or team that handles the infrastructure of an instance.
_Avoid_: Admin (for this person)

**Controller**:
Software that watches platform resources and acts on them. Core has one controller, and an Integration can have its own.
_Avoid_: Operator

**Public domain**:
The domain of an instance that asks for no certificate. It is the one without the `app.` prefix.
_Avoid_: Public host

**App domain**:
The domain of an instance that accepts only a caller with a valid user certificate. It is the public domain with the `app.` prefix.
_Avoid_: App host

**Sign-in domain**:
The domain of an instance that asks for a user certificate and does not require one. It serves only the start of a sign-in. It is the public domain with the `auth.` prefix.
_Avoid_: Auth host, login domain

**Platform resource (CRD)**:
A User, Group, Role, Invite, Integration, UserSync, GroupSync, or RoleSync. "CRD" in this project means a platform resource.
_Avoid_: Object, resource (alone)

### Users and access

**User**:
A person on an instance. The name of the User resource identifies the person, and it does not change.

**Callsign**:
The name that a User shows to other people. It can change. It does not identify the User.
_Avoid_: Username, display name (for a User)

**Admin**:
A User who holds the `admin` Role, directly or through a Group.
_Avoid_: Superadmin, administrator

**Group**:
A named set of Users. A Group can have one parent Group, so the Groups form a tree. Roles can be assigned to a Group. The members of the Group, and of every Group below it, inherit those Roles as effective Roles.

**Member**:
A User that is in a Group. A User holds a Role and is not a member of it.

**Manager**:
A User who manages a Group. A manager adds and removes the members and the child Groups of the Group. A manager of a Group also manages each Group below it. A User who holds the `group-admin` Role manages each Group.

**Role**:
A named label that a User holds. Core and each Integration read the Roles and decide for themselves what a Role allows.
_Avoid_: Permission

**Assigned**:
Named directly on the platform resource itself.

**Effective**:
True after inheritance through the Group tree. The effective Groups of a User are their assigned Groups and each ancestor of those Groups. The effective Groups of a Group are its ancestors.

**Pending**:
The state of a User who is not active yet. The User waits for approval and for a user certificate.

**Active**:
The state of a User who is approved and has a user certificate.

**Revoked**:
The state of a User who lost access. It is permanent.

### Enrollment and certificates

**Invite**:
An offer to enroll, made by an admin. It sets the initial Groups and Roles of the new User. Several Invites can be open at the same time, and each can grant different Groups and Roles.

**Invite code**:
The secret that lets a person use an Invite. A person redeems it to start enrollment.

**Enrollment**:
The process that makes a person an active User. It starts when the person redeems an invite code and ends when they have their first user certificate.
_Avoid_: Registration, sign-up, onboarding

**Approval code**:
The code that a pending User shows to an admin, so that the admin approves the correct person.

**User certificate**:
The certificate that identifies one User.
_Avoid_: mTLS certificate, identity certificate, client certificate (for this certificate)

**Accepted credential**:
The record of one user certificate that the instance accepts now.

**Withdrawn**:
The state of a user certificate that the instance accepts no more. A User is revoked, and a certificate is withdrawn.

**Renewal**:
A new user certificate for a User who has one.
_Avoid_: Replacement

### Integrations

**Integration**:
Software that is installed on a platform and uses its Users, Groups, and Roles. One Integration resource registers it.
_Avoid_: Product, app, plugin

**Integration role**:
A Role that an Integration defines in its Integration resource. Core does not delete it while the Integration defines it.
_Avoid_: Extra role

**Sync**:
An Integration's report on one User, Group, or Role that it chose to handle: a UserSync, GroupSync, or RoleSync. It tells if the work was successful, and it grants nothing.
_Avoid_: Binding, UserBinding

**Synced**:
The state of a Sync when the Integration completed its work for the current version of the resource.
_Avoid_: Provisioned

### Sign-in

**OpenID Provider**:
The part of core that tells an Integration who a User is. It uses the OpenID Connect (OIDC) protocol.
_Avoid_: Identity provider, IdP, SSO server

**OIDC client**:
An Integration that uses the OpenID Provider. It sets `spec.oidc` in its Integration resource.
_Avoid_: Relying party, app

**OIDC client secret**:
The secret that an OIDC client shows to the OpenID Provider. Core writes it into a Secret in the namespace of the Integration.

**OIDC client key**:
The key that core computes each OIDC client secret from. An instance has one OIDC client key.

**Sign-in**:
The process that tells an OIDC client who a User is. The User shows their user certificate to the OpenID Provider.
_Avoid_: Login, authentication (for this process)

**OpenDefence app**:
The application on the device of a User that holds their user certificate.

**Handoff**:
The move of a sign-in from a browser that has no user certificate to the OpenDefence app.
