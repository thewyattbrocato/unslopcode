class Base(Exception):
    pass


class Child(Base):
    pass


Child = Base

try:
    pass
except Base:
    pass
except Child:
    pass
