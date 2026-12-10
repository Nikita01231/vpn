from aiogram.fsm.state import State, StatesGroup


class TopUp(StatesGroup):
    amount = State()
    proof = State()


class Balance(StatesGroup):
    amount = State()
    reason = State()


class Restrict(StatesGroup):
    reason = State()


class Search(StatesGroup):
    query = State()


class Broadcast(StatesGroup):
    content = State()
    confirm = State()


class NewPlan(StatesGroup):
    name = State()
    price = State()
    days = State()


class AddKeys(StatesGroup):
    keys = State()


class RejectTopup(StatesGroup):
    reason = State()


class DirectMsg(StatesGroup):
    text = State()
