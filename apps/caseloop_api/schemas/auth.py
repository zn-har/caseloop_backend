import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from ..auth.passwords import MAX_LENGTH, MIN_LENGTH

# Deliberately plain: the confirmation email is the real test of an address.
EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalised_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 254 or not EMAIL_SHAPE.match(value):
        raise ValueError("Enter a valid email address.")
    return value


Email = Annotated[str, AfterValidator(normalised_email)]
# Length is the rule that matters (NIST SP 800-63B); no forced symbols or digits.
Password = Annotated[str, Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)]
Token = Annotated[str, Field(min_length=20, max_length=200)]
Code = Annotated[str, Field(min_length=6, max_length=12)]
SignUpRole = Literal["client", "lawyer"]


class SignUp(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=120)
    email: Email
    password: Password
    role: SignUpRole
    acceptTerms: Literal[True]

    @model_validator(mode="after")
    def password_is_not_the_email(self):
        if self.password.strip().lower() == self.email:
            raise ValueError("Choose a password that is not your email address.")
        return self


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    # No length rule here: a sign-in should fail as "incorrect", not reveal the policy.
    password: str = Field(min_length=1, max_length=MAX_LENGTH)


class EmailOnly(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email


class TokenOnly(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Token


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Token
    password: Password


class CodeEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: Code


Stage = Literal["signed_out", "two_factor", "signed_in"]


class AuthStage(BaseModel):
    stage: Stage


class SsoProvider(BaseModel):
    key: str
    label: str
