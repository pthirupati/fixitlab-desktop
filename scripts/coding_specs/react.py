"""React labs: real components with JSX and hooks, rendered and tested with React (runtime "react")."""
from coding_specs import _framework, _react_a, _react_b, _react_c, _react_d, _react_e

LABS: list = []
_lab = _framework.table("react", LABS)
for _part in (_react_a, _react_b, _react_c, _react_d, _react_e):
    _part.add(_lab)
