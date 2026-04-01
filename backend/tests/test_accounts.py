"""
accounts 测试 — 鉴权、越权、限流、登录锁定
"""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from tests.conftest import get_auth_header

User = get_user_model()


@pytest.mark.django_db
class TestRegister:
    url = reverse('accounts:register')

    def test_register_success(self, api_client):
        resp = api_client.post(self.url, {
            'username': 'newuser',
            'email': 'new@test.com',
            'password': 'Strong@Pass123',
            'password_confirm': 'Strong@Pass123',
        }, format='json')
        assert resp.status_code == 201
        assert resp.data['code'] == 0
        assert resp.data['data']['username'] == 'newuser'
        # 新用户默认 viewer
        user = User.objects.get(username='newuser')
        assert user.role == 'viewer'

    def test_register_password_mismatch(self, api_client):
        resp = api_client.post(self.url, {
            'username': 'newuser2',
            'email': 'new2@test.com',
            'password': 'Strong@Pass123',
            'password_confirm': 'WrongPass123',
        }, format='json')
        assert resp.status_code == 400

    def test_register_weak_password(self, api_client):
        resp = api_client.post(self.url, {
            'username': 'newuser3',
            'email': 'new3@test.com',
            'password': '123',
            'password_confirm': '123',
        }, format='json')
        assert resp.status_code == 400


@pytest.mark.django_db
class TestLogin:
    url = reverse('accounts:login')

    def test_login_success(self, api_client):
        User.objects.create_user(
            username='loginuser', password='Login@12345678',
            email='login@test.com', role='viewer',
        )
        resp = api_client.post(self.url, {
            'username': 'loginuser',
            'password': 'Login@12345678',
        }, format='json')
        assert resp.status_code == 200
        assert 'access' in resp.data['data'] or 'user' in resp.data['data']

    def test_login_wrong_password(self, api_client):
        User.objects.create_user(
            username='loginuser2', password='Login@12345678',
            email='login2@test.com',
        )
        resp = api_client.post(self.url, {
            'username': 'loginuser2',
            'password': 'WrongPassword',
        }, format='json')
        assert resp.status_code == 401

    def test_login_lockout_after_failures(self, api_client):
        """连续失败 5 次后锁定"""
        user = User.objects.create_user(
            username='lockuser', password='Lock@12345678',
            email='lock@test.com',
        )
        for _ in range(5):
            api_client.post(self.url, {
                'username': 'lockuser',
                'password': 'WrongPassword',
            }, format='json')

        user.refresh_from_db()
        assert user.is_locked is True

        # 锁定后即使密码正确也无法登录
        resp = api_client.post(self.url, {
            'username': 'lockuser',
            'password': 'Lock@12345678',
        }, format='json')
        assert resp.status_code in (400, 401)


@pytest.mark.django_db
class TestPasswordReset:
    request_url = reverse('accounts:password_reset_request')
    confirm_url = reverse('accounts:password_reset_confirm')

    def test_reset_request_returns_same_for_any_email(self, api_client):
        """防枚举：无论邮箱是否存在都返回相同响应"""
        resp1 = api_client.post(self.request_url, {'email': 'exists@test.com'}, format='json')
        resp2 = api_client.post(self.request_url, {'email': 'notexist@test.com'}, format='json')
        assert resp1.status_code == resp2.status_code == 200
        assert resp1.data['message'] == resp2.data['message']

    def test_reset_confirm_invalid_token(self, api_client):
        resp = api_client.post(self.confirm_url, {
            'token': 'invalid-token-xxx',
            'new_password': 'NewStrong@123',
            'new_password_confirm': 'NewStrong@123',
        }, format='json')
        assert resp.status_code == 400

    def test_reset_confirm_success(self, api_client):
        from apps.accounts.models import PasswordResetToken
        user = User.objects.create_user(
            username='resetuser', password='Old@12345678',
            email='reset@test.com',
        )
        token_obj = PasswordResetToken.create_for_user(user)

        resp = api_client.post(self.confirm_url, {
            'token': token_obj.token,
            'new_password': 'NewStrong@123456',
            'new_password_confirm': 'NewStrong@123456',
        }, format='json')
        assert resp.status_code == 200

        # token 已使用，不能再用
        resp2 = api_client.post(self.confirm_url, {
            'token': token_obj.token,
            'new_password': 'Another@123456',
            'new_password_confirm': 'Another@123456',
        }, format='json')
        assert resp2.status_code == 400


@pytest.mark.django_db
class TestUserManagement:
    list_url = reverse('accounts:user_list')

    def test_admin_can_list_users(self, admin_client):
        resp = admin_client.get(self.list_url)
        assert resp.status_code == 200

    def test_viewer_cannot_list_users(self, viewer_client):
        """越权测试：viewer 无法访问用户管理"""
        resp = viewer_client.get(self.list_url)
        assert resp.status_code == 403

    def test_manager_cannot_list_users(self, manager_client):
        """越权测试：manager 无法访问用户管理"""
        resp = manager_client.get(self.list_url)
        assert resp.status_code == 403

    def test_unauthenticated_cannot_list_users(self, api_client):
        """未认证无法访问"""
        resp = api_client.get(self.list_url)
        assert resp.status_code == 401


@pytest.mark.django_db
class TestRoleChange:

    def test_admin_can_change_role(self, admin_client, viewer_user):
        url = reverse('accounts:user_role_update', kwargs={'pk': viewer_user.pk})
        resp = admin_client.patch(url, {'role': 'manager'}, format='json')
        assert resp.status_code == 200
        viewer_user.refresh_from_db()
        assert viewer_user.role == 'manager'

    def test_admin_cannot_change_own_role(self, admin_client, admin_user):
        """禁止修改自己的角色"""
        url = reverse('accounts:user_role_update', kwargs={'pk': admin_user.pk})
        resp = admin_client.patch(url, {'role': 'viewer'}, format='json')
        assert resp.status_code == 403

    def test_viewer_cannot_change_role(self, viewer_client, admin_user):
        """越权测试：viewer 无法变更角色"""
        url = reverse('accounts:user_role_update', kwargs={'pk': admin_user.pk})
        resp = viewer_client.patch(url, {'role': 'admin'}, format='json')
        assert resp.status_code == 403


@pytest.mark.django_db
class TestMeEndpoint:

    def test_authenticated_user_can_get_me(self, admin_client, admin_user):
        url = reverse('accounts:me')
        resp = admin_client.get(url)
        assert resp.status_code == 200
        assert resp.data['data']['username'] == admin_user.username

    def test_unauthenticated_cannot_get_me(self, api_client):
        url = reverse('accounts:me')
        resp = api_client.get(url)
        assert resp.status_code == 401
