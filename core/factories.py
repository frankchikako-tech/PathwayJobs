import factory

from accounts.models import User
from employers.models import Employer


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.Sequence(lambda n: f"user{n}@example.com")
    role = User.Role.STUDENT

    @factory.post_generation
    def password(self, create, extracted, **kwargs):
        self.set_password(extracted or "testpass123!")
        if create:
            self.save()


class StudentFactory(UserFactory):
    role = User.Role.STUDENT


class EmployerUserFactory(UserFactory):
    role = User.Role.EMPLOYER


class AdminFactory(UserFactory):
    role = User.Role.ADMIN
    is_staff = True


class EmployerFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Employer

    owner = factory.SubFactory(EmployerUserFactory)
    name = factory.Sequence(lambda n: f"Employer {n}")
    verification_status = Employer.VerificationStatus.VERIFIED
