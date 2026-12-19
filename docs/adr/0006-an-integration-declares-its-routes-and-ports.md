# An Integration declares its routes and ports

An Integration declares the HTTP routes and the ports that it needs in its Integration resource, and core creates them. Core assigns no ports. The Integration must define each port request beforehand in its manifest, one to one. The value can be a Zarf template that gets its value at install time.
