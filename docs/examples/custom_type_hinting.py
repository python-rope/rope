from rope.base.oi.type_hinting.factory import TypeHintingFactory
from rope.base.oi.type_hinting.providers import composite, inheritance, interfaces


class ReturnProvider(interfaces.IReturnProvider):
    def __init__(self, resolver):
        self.resolve = resolver

    def __call__(self, pyfunc):
        for line in (pyfunc.get_doc() or "").splitlines():
            marker, _, hint = line.strip().partition(":")
            if marker == "returns-type" and hint.strip():
                return self.resolve(hint.strip(), pyfunc)
        return None


class Factory(TypeHintingFactory):
    def make_return_provider(self):
        return composite.ReturnProvider(
            inheritance.ReturnProvider(ReturnProvider(self.make_resolver())),
            super().make_return_provider(),
        )


factory = Factory()
