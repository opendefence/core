# A Role is only a name

Core cannot decide what an Integration does with a Role. A Role is thus only a name, without a list of permissions. Each reader of a Role decides for itself what the Role allows.

Core is one of those readers. In core, the `admin` Role is the highest authority and has all permissions. A holder of the `group-admin` Role can manage every Group, whether or not they are a member of that Group. A holder of the `role-admin` Role can manage every Role.
